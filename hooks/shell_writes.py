"""Shell write-target and state-protection analysis for the plan-approval gate.

Pure leaf module (imports only `shellwords` and stdlib at module load time). Detects shell commands,
inline scripts, and patches that write into `.lucid-lab/` or `.mycelium-extra/`, as well as shell
commands that attempt to pass user consent phrases to host CLIs.

`hooks/gate.py` imports and re-exports every public symbol here so external callers keep working.
"""

import ast
import glob
import io
import os
import re
import sys
import tokenize as pytokenize  # local alias: shellwords provides tokenize()

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from shellwords import (
    FunctionScopes,
    HEAD_SKIP,
    RUNNERS,
    SHELLS,
    SHELL_C,
    VALUE_FLAGS,
    WRAPPERS,
    WRAPPER_FLAGS,
    WRAPPER_OPERANDS,
    WRAPPER_OPTIONS,
    Word,
    bundled_option,
    cd_target,
    command_words,
    fed_segments,
    is_assignment,
    is_separator,
    move_folder,
    option_width,
    pipe_stage,
    scoped_segments,
    script_chdir,
    segments,
    split_option,
    tokenize,
    wrapper_text,
)

STATE_DIR = ".lucid-lab"
# the folder name as a whole word: `.lucid-lab-artifacts/` (UD-08) and `.lucid-labs` are other folders
STATE_WORD = re.compile(re.escape(STATE_DIR) + r"(?![\w-])")

WRITE_ALL = {"rm", "rmdir", "mv", "tee", "touch", "truncate", "mkdir", "chmod", "chown", "shred",
             "unlink"}  # every path argument is written
WRITE_LAST = {"cp", "ln", "install", "rsync", "scp"}  # only the destination is written
WRITE_CODE = re.compile(
    r"""open\s*\([^)]*,\s*(mode\s*=\s*)?['"][^'"]*[wax+]|\.write(_text|_bytes|lines)?\s*\("""
    r"|\b(json|pickle)\.dump\s*\(|\bshutil\.\w+\s*\(|\bsubprocess\.|\bos\.system\s*\("
    r"|\bos\.(remove|unlink|rename|renames|replace|makedirs|mkdir|rmdir|removedirs|truncate|symlink"
    r"|link|chmod|mknod|open)\s*\(|\.(unlink|touch|mkdir|rmdir|rename|symlink_to|chmod)\s*\(|\bPath\s*\([^)]*\)\.replace\s*\("
    # ponytail: a bare `.replace(` is str.replace in most code, so only `Path(...).replace(` and os.replace count;
    # a Path held in a variable and replaced is missed
    r"|\b(writeLines|saveRDS|save|write\.(csv|table|delim)|write_(csv|tsv|delim|lines|json|rds)"
    r"|file\.(remove|rename|create|copy|append)|unlink|dir\.create|sink|system2?)\s*\("
    r"|\bcat\s*\([^)]*\bfile\s*=")

INLINE_CODE = {"perl", "node", "nodejs", "ruby", "awk", "gawk", "mawk"}  # a program naming the folder is denied
CHDIR_FLAGS = {"env": ("-C", "--chdir"), "make": ("-C", "--directory"), "gmake": ("-C", "--directory"),
               "sudo": ("-D", "--chdir"), "srun": ("-D", "--chdir"), "unshare": ("-w", "--wd"),
               "mpirun": ("-wdir", "--wdir", "-wd"), "mpiexec": ("-wdir", "--wdir", "-wd")}

HOST_CLIS = {"claude", "codex", "opencode", "agy"}
# words that may stand before a host CLI
HOST_LEADERS = {"env", "sudo", "doas", "command", "exec", "nohup", "timeout", "nice", "time", "stdbuf", "setsid",
                "npx", "bunx", "uvx", "pnpm", "dlx", "{", "!", "then", "do", "else", "elif", "if", "while", "until"}

WRITE_CONTENT = {"write", "writelines", "write_text", "write_bytes"}
PURE_CALLS = {"join", "getcwd", "abspath", "realpath", "normpath", "relpath", "dirname", "basename",
              "expanduser", "str", "repr", "format"}

PATCH_TARGET = re.compile(r"^\*\*\* (Add File|Update File|Delete File|Move to): (.+)$", re.M)
SHELL_PATCH_TARGET = re.compile(r"^[ \t'\"]*\*\*\* (?:Add File|Update File|Delete File|Move to): (.+?)['\"]?[ \t]*$", re.M)
LEGACY_STATE_WORD = re.compile(re.escape(".mycelium-extra") + r"(?![\w-])")


def _state_path(root, *parts):
    return os.path.join(root, STATE_DIR, *parts)


def flag_values(args, flags, many=False):
    values = []
    for j, token in enumerate(args):
        if token in flags and j + 1 < len(args) and not args[j + 1].startswith("-"):
            values.append(args[j + 1])
            k = j + 2
            while many and k < len(args) and not args[k].startswith("-"):
                values.append(args[k])
                k += 1
        elif "=" in token and token.split("=", 1)[0] in flags:
            values.append(token.split("=", 1)[1])
    return values


def after_word(tokens, word):
    for j, token in enumerate(tokens):
        if os.path.basename(token) == word:
            return tokens[j + 1:]
    return []


def job_cwd(tokens, cwd):
    """Where an sbatch job runs: its `-D`/`--chdir` folder, relative to where sbatch ran."""
    args = after_word(tokens, "sbatch")
    folders = flag_values(args, ("-D", "--chdir")) + [t[2:] for t in args if t.startswith("-D") and len(t) > 2]
    return move_folder(cwd, folders[-1]) if folders else cwd


def stdin_cwd(reader, text, cwd):
    """The folder code on stdin runs in: a shell's is the current one; an sbatch job script's is its `-D` or
    `--chdir` option, else its own `#SBATCH -D` line."""
    if os.path.basename(reader[0]) != "sbatch":
        return cwd
    folder = job_cwd(reader, cwd)
    return folder if folder != cwd or not script_chdir(text) else move_folder(cwd, script_chdir(text))


def option_cwd(tokens, cwd):
    """The folder `env -C DIR CMD` or `make -C DIR` runs in; `cwd` when the command has no such option."""
    head = os.path.basename(tokens[0])
    flags = CHDIR_FLAGS.get(head, ())
    if not flags:  # `grep -C3`, `tar -C`: only env and make move the folder here
        return cwd
    args = tokens[1:]
    folders = flag_values(args, flags) + [t[2:] for t in args if t.startswith("-C") and len(t) > 2]
    for j, token in enumerate(args):  # `sudo -nD DIR CMD`: the option ends a bundle of flags
        _, flag, inline = bundled_option(token, head)
        if flag in flags and (inline or j + 1 < len(args)):
            folders.append(inline or args[j + 1])
    for folder in folders:
        cwd = move_folder(cwd, folder)
    return cwd


def consent_phrases(phrases=None):
    """The messages only the user may send: each pattern takes the whole message."""
    if phrases is not None:
        return phrases
    import mode
    import prompt_router
    return (
        prompt_router.APPROVE,
        prompt_router.EXPLORE_GRANT,
        prompt_router.HINTS_TOGGLE,
        prompt_router.GATE_TOGGLE,
        mode.MODE_CMD,
        prompt_router.GOAL,
        prompt_router.CARD_ASK,
        prompt_router.FREEZE,
        re.compile(r"^\s*" + prompt_router.SEND_PACKET.pattern),
        re.compile(r"^\s*" + prompt_router.CONFIRM_WRITE.pattern),
    )


def hands_consent_to_host(command, depth=0, phrases=None):
    """The consent phrase a Bash command passes to `claude`, `codex`, `opencode` or `agy`, or None.

    A host CLI started from the agent's own shell fires the prompt hook (the repository's native evidence), so
    its prompt would read as the user's typing. The prompt may be an argument, a here-string, a heredoc, text piped
    through any number of stages or a brace group, a file the same command wrote and feeds in with `<`, or the
    values of a `for` loop it uses as `$var`. A command inside a quoted payload (`bash -c '...'`, `if`, `do`) is
    read the same way.
    """
    if depth > 3:
        return None
    phrases = consent_phrases(phrases)
    texts, piped, written, loop_values = [], [], {}, []
    for tokens, _, _, own, before in scoped_segments(command, texts):
        plain = tokens[next((k for k, t in enumerate(tokens) if not is_assignment(t)), len(tokens)):]
        if before not in ("|", "|&") and plain[:1] not in (["}"], [")"]):  # a new pipeline starts here
            piped = []
        for j, token in enumerate(plain[:-1]):
            if token in (">", ">>"):  # echo approve > f; claude -p < f
                written[plain[j + 1]] = plain[1:j] + list(own)
        if plain[:1] == ["for"] and "in" in plain:
            loop_values += plain[plain.index("in") + 1:]
        for token in plain:
            if re.search(r"\s", token) and token != " ".join(plain):  # a quoted payload that is itself a command
                found = hands_consent_to_host(token, depth + 1, phrases=phrases)
                if found:
                    return found
        host = next((k for k, t in enumerate(plain) if os.path.basename(t) in HOST_CLIS
                     and all(os.path.basename(u) in HOST_LEADERS or u.startswith("-") or is_assignment(u)
                             or "CLAUDE" in u.upper() for u in plain[:k])), None)
        if host is not None:
            args = plain[host + 1:]
            candidates = args + list(own) + (piped if before in ("|", "|&") else [])
            for j, token in enumerate(args[:-1]):
                if token == "<":
                    candidates += written.get(args[j + 1], [])
            if any("$" in t for t in args):
                candidates += loop_values
            for candidate in candidates:
                for line in re.split(r"\r?\n|\\n", candidate):
                    if any(p.match(line) for p in phrases):
                        return line.strip()
        piped += plain[1:] + list(own)
    return None


def writes_state(command, root, cwd):
    """True if the command visibly writes into the gate's state folder.

    Redirect and file-command targets are resolved against the folder, so a
    command that only mentions it (reading it, or writing text about it
    elsewhere) passes. A runner's code cannot be traced: it counts when it
    gets a path in the folder, or when its code mentions the folder and writes.
    """
    state = os.path.realpath(_state_path(root))
    bodies = []
    all_tokens = tokenize(command, bodies)
    bound = binds_state(all_tokens)
    values = literal_values(all_tokens)
    virtual_cwd, used, written = cwd, 0, {}
    parts, feeds, functions = list(scoped_segments(command)), {}, FunctionScopes()  # feeds: segment -> piped texts
    stack = []  # folders saved on `(`
    for index, (tokens, opened, closed, _, _) in enumerate(parts):
        for _ in range(closed):  # `(cd D); cmd` runs cmd in the folder the `(` left
            virtual_cwd = stack.pop() if stack else virtual_cwd
        for _ in range(opened):
            stack.append(virtual_cwd)
        heredocs = sum(1 for t in tokens if t in ("<<", "<<-"))
        own, used = bodies[used:used + heredocs], used + heredocs
        for j, token in enumerate(tokens[:-1]):
            if own and token in (">", ">>"):  # cat > run.py <<EOF: run.py's code is that heredoc
                written[tokens[j + 1]] = "\n".join(own)
        own += [written[t] for t in tokens if t in written]
        plain = command_words(tokens)  # `then cd DIR`, `time cd DIR` move like `cd DIR`
        virtual_cwd = functions.visit(parts, index, plain, virtual_cwd)  # a `cd` in a function body stays there
        # `echo $(rm FILE)`, `cd "$(rm FILE)"` and an unquoted heredoc's `$(...)` run their commands
        for word in list(tokens) + [b for b in own if isinstance(b, Word)]:
            for inner in getattr(word, "subs", ()):  # a loop, not `any(...)`: one stack frame less per nesting level
                if writes_state(inner, root, virtual_cwd):
                    return True
        if plain[0] in ("cd", "pushd"):
            virtual_cwd = virtual_cwd if pipe_stage(parts, index) else cd_target(virtual_cwd, plain)
            continue

        def inside(token):
            if "`" not in token and "$(" not in token:
                token = re.sub(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?",
                               lambda m: values.get(m.group(1), m.group(0)), token)
            if "$" in token or "`" in token:  # unresolvable: may hold a path into the folder
                return bool(STATE_WORD.search(token)) or bound
            path = os.path.realpath(os.path.join(virtual_cwd, os.path.expanduser(token)))
            return path == state or path.startswith(state + os.sep)

        def ancestor(token):
            """Whether token names the state folder or a folder holding it (`.`, `..`, `$PWD`, `*`, `.*`)."""
            token = re.sub(r"\$(?:\{(PWD|HOME)\}|(PWD|HOME)(?![A-Za-z0-9_]))",
                           lambda m: virtual_cwd if "PWD" in m.group(0) else os.path.expanduser("~"), token)
            if "$" in token or "`" in token:  # ponytail: an unresolved expansion is not guessed to be an ancestor
                return False
            path = os.path.join(virtual_cwd, os.path.expanduser(token))
            for found in glob.glob(path) if re.search(r"[*?\[]", token) else [path]:
                found = os.path.realpath(found).rstrip(os.sep) + os.sep
                if (state + os.sep).startswith(found):
                    return True
            return False

        at = state_head(tokens)[0]
        if at < len(tokens) and os.path.basename(tokens[at]) in SHELLS | {"sbatch"}:  # `echo 'rm F' | bash`
            for text in feeds.get(index, []):
                if writes_state(text, root, stdin_cwd(tokens[at:], text, virtual_cwd)):
                    return True
        for k in fed_segments(parts, index):
            feeds.setdefault(k, []).append(" ".join(tokens[1:]))
        saved, virtual_cwd = virtual_cwd, option_cwd(plain, virtual_cwd)  # `inside` reads virtual_cwd
        if segment_writes(tokens, own, command, inside, root, virtual_cwd, ancestor):
            return True
        virtual_cwd = saved
    return False


def literal_values(tokens):
    """Variables the command sets, each exactly once, to a literal value."""
    values, seen = {}, set()
    for token in tokens:
        if is_assignment(token):
            name, value = token.split("=", 1)
            if name in seen or "$" in value or "`" in value:
                values.pop(name, None)
            else:
                values[name] = value
            seen.add(name)
    return values


def names_state(code, root, cwd, python=False):
    """Whether code names the state folder as a target, not as text it writes elsewhere.

    For Python, a string literal counts when it is a path (no whitespace) or a
    shell command that writes the folder; prose and multi-line strings are text
    (a file's new content), and a comment is not code. A literal that only reaches
    a `.write()` call's content, through path-building calls such as `os.path.join`,
    is text too. Python that this interpreter cannot parse (3.8+ syntax on 3.6) is
    scanned token by token for the same literals; other code (R, perl) counts on
    any mention.
    """
    # ponytail: a state path split across pieces or hidden in a multi-line string passes;
    # data-flow tracking if that ever shows up in real use
    def target(value):
        return isinstance(value, str) and STATE_WORD.search(value) is not None and (
            not value.split(None, 1)[1:] or "\n" not in value and writes_state(value, root, cwd))
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        values = string_literals(code) if python else None
        return STATE_WORD.search(code) is not None if values is None else any(target(value) for value in values)
    text = written_text(tree)
    for node in ast.walk(tree):
        kind = type(node).__name__
        value = node.value if kind == "Constant" else node.s if kind == "Str" else None
        if id(node) not in text and target(value):
            return True
    return False


def written_text(tree):
    """ids of the string literals that are only content handed to a `.write()` call."""
    found = set()

    def descend(node):
        kind = type(node).__name__
        if kind == "Call":
            name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if name not in PURE_CALLS:
                return  # its result is not plain text: open(...).read(), a write, a delete
            children = list(node.args) + [keyword.value for keyword in node.keywords]
            children += [node.func.value] if type(node.func).__name__ == "Attribute" else []
        else:
            if kind in ("Constant", "Str"):
                found.add(id(node))
            children = ast.iter_child_nodes(node)
        for child in children:
            descend(child)

    for node in ast.walk(tree):
        if type(node).__name__ == "Call" and getattr(node.func, "attr", None) in WRITE_CONTENT:
            for arg in node.args:
                descend(arg)
    return found


def string_literals(code):
    """The string literals of Python source, read by its tokens; None if it does not tokenize."""
    values = []
    try:
        for token in pytokenize.generate_tokens(io.StringIO(code).readline):
            if pytokenize.tok_name.get(token[0]) in ("STRING", "FSTRING_MIDDLE"):
                try:
                    values.append(ast.literal_eval(token[1]))
                except (SyntaxError, ValueError):
                    values.append(token[1])  # an f-string: its raw text
    except (pytokenize.TokenError, SyntaxError):
        return None
    return values


def binds_state(tokens):
    """Whether a variable in the command may hold a path into the state folder."""
    for j, token in enumerate(tokens):
        if is_assignment(token) and STATE_WORD.search(token):
            return True
        if token == "in" and j >= 2 and tokens[j - 2] == "for":
            for item in tokens[j + 1:]:
                if is_separator(item):
                    break
                if STATE_WORD.search(item):
                    return True
    return False


def git_wipes_state(args, ancestor):
    """`git clean` with -x/-X and `git stash` with -a/--all remove the state folder (untracked or ignored) unless
    a pathspec or an exclude names a folder that does not hold it."""
    rest, j = [], 0
    while j < len(args):  # skip git's own options (`-C DIR`, `-c k=v`)
        if args[j] in ("-C", "-c"):
            j += 2
        elif args[j].startswith("-"):
            j += 1
        else:
            rest = args[j:]
            break
    if not rest or rest[0] not in ("clean", "stash"):
        return False
    sub, flags = rest[0], rest[1:]
    shorts = "".join(t[1:] for t in flags if re.match(r"^-[A-Za-z]+$", t))
    if sub == "clean":
        if not re.search(r"[xX]", shorts) or "n" in shorts or "--dry-run" in flags:
            return False
    elif not (re.search(r"a", shorts) or "--all" in flags) or flags[:1] in (["pop"], ["apply"], ["list"], ["drop"],
                                                                            ["show"]):
        return False
    if any(STATE_WORD.search(t) for t in flags):  # `-e .lucid-lab`, `:(exclude).lucid-lab`
        return False
    values = {flags[k + 1] for k, t in enumerate(flags[:-1]) if t in ("-e", "--exclude", "-m", "--message")}
    pathspecs = [t for t in flags if not t.startswith("-") and t not in values and t not in ("push", "save")]
    return not pathspecs or any(ancestor(t) for t in pathspecs)


def state_head(tokens):
    """(index of the program in `tokens`, whether it is shell text, the shell text of its wrappers): wrappers,
    their options and values are skipped (`sudo -nu me rm F`, `su -c CMD`, `sudo -s CMD`, `mpirun --mca a b CMD`)."""
    i, previous, wrapper, lead, shell_mode, texts = 0, "", None, 0, False, []
    while i < len(tokens) and (tokens[i] in WRAPPERS - {"xargs", "parallel"} or tokens[i] in HEAD_SKIP
                               or is_assignment(tokens[i]) or tokens[i].startswith("-")
                               or wrapper in ("mpirun", "mpiexec") and tokens[i] == ":"
                               or previous in VALUE_FLAGS and previous not in WRAPPER_FLAGS.get(wrapper, ())
                               or re.match(r"^\d+[smhd]?$", tokens[i])
                               or lead and not tokens[i].startswith("-")):  # xargs/parallel: targets come on stdin, read below
        step = 2 if tokens[i] == "function" else 1
        if lead and tokens[i] not in WRAPPERS and not tokens[i].startswith("-"):
            lead -= 1  # `flock LOCK CMD`: the operand is not the command
        elif tokens[i] in WRAPPERS:
            wrapper, lead = tokens[i], WRAPPER_OPERANDS.get(tokens[i], 0)
            if wrapper_text(tokens, i) is not None:
                texts.append(wrapper_text(tokens, i))  # `su -c CMD`, `flock LOCK -c CMD`: CMD is shell text
        flag, inline = split_option(tokens[i], WRAPPER_OPTIONS.get(wrapper, ((), ()))[0])
        letters = ""
        if not flag:  # `sudo -nu me CMD`: flags bundled in front of an option with a value
            letters, flag, inline = bundled_option(tokens[i], wrapper)
        if wrapper == "sudo" and (tokens[i] in ("-s", "--shell", "-i", "--login") or letters and set(letters) & set("si")):
            shell_mode = True
        if flag and inline is None:  # `sudo -u USER CMD`: the option's value is not the command
            step = option_width(wrapper, flag, inline)
            lead = 0 if wrapper == "taskset" and flag in ("-c", "--cpu-list") else lead
        previous = tokens[min(i + step, len(tokens)) - 1]  # the last word taken
        i += step
    return i, shell_mode, texts


def segment_writes(tokens, bodies, command, inside, root, cwd, ancestor=lambda token: False):
    for j, token in enumerate(tokens[:-1]):
        if (token.startswith(">") or token == "&>") and inside(tokens[j + 1]):  # >, >>, >|, >&, &>, 1>&2
            return True
    i, shell_mode, texts = state_head(tokens)
    if any(writes_state(text, root, cwd) for text in texts):
        return True
    if i >= len(tokens):
        return False
    if shell_mode:  # `sudo -s 'rm F'`, `sudo -i rm F`: the rest is shell text
        return writes_state(" ".join(tokens[i:]), root, cwd)
    head, args = os.path.basename(tokens[i]), tokens[i + 1:]
    code = [args[j + 1] for j, t in enumerate(args[:-1]) if t in ("-c", "-e", "--eval", "<<<")]
    if head in SHELLS and any(SHELL_C.match(t) for t in args):
        # `-lc`, `-ec`, `-ce`, `-c -l CMD`: the payload is the first word that is not an option, and later
        # words (`$0`, arguments) are read too, so a reordering cannot hide the code
        code = [t for j, t in enumerate(args) if not t.startswith("-") and (j == 0 or args[j - 1] not in (
            ">", ">>", "<", "<<", "<<-"))] + code
    stdin = [args[j + 1] for j, t in enumerate(args[:-1]) if t == "<"]
    positional, skip = [], False
    for token in args:
        if skip or token in code:
            skip = False
            continue
        skip = token in (">", ">>", "<", "<<", "<<-", "<<<")
        if not skip and not token.startswith("-") and not token.startswith(">"):
            positional.append(token)
        elif token.startswith("-") and "=" in token:  # `--out=.lucid-lab/x`: the value is a path
            positional.append(token.split("=", 1)[1])
    if head in SHELLS:
        if any(writes_state(payload, root, cwd) for payload in code + bodies):
            return True
        if code:
            return False
    if head == "sbatch" and any(writes_state(payload, root, stdin_cwd(tokens[i:], payload, cwd))
                                for payload in code + bodies):
        return True  # the job script on stdin
    if head == "eval":
        return writes_state(" ".join(args), root, cwd)
    if head in ("xargs", "parallel"):  # its targets arrive on stdin
        return (any(os.path.basename(t) in WRITE_ALL | WRITE_LAST for t in args)
                and any(inside(t) for part in segments(command) for t in part))
    if head in WRITE_ALL:
        if any(inside(t) for t in positional):
            return True
        # a folder that holds the state folder, removed or moved whole (`rm -rf .`, `mv . /tmp/x`); the
        # destination of a move is not moved itself
        if head == "rm" and any(t == "--recursive" or re.match(r"^-[A-Za-z]*[rR]", t) for t in args):
            return any(ancestor(t) for t in positional)
        if head == "mv":
            return any(ancestor(t) for t in (positional if "-t" in args else positional[:-1]))
        return False
    if head in WRITE_LAST:
        targets = positional[-1:] + [t.split("=", 1)[1] for t in args if t.startswith("--target-directory=")]
        targets += [args[j + 1] for j, t in enumerate(args[:-1]) if t == "-t"]
        if any(inside(t) for t in targets):
            return True
        return (head == "rsync" and any(t == "--del" or t.startswith("--delete") for t in args)
                and STATE_DIR not in " ".join(args) and any(ancestor(t) for t in positional[-1:]))
    if head == "dd":
        return any(t.startswith("of=") and inside(t[3:]) for t in args)
    if head in ("sed", "perl") and any(re.match(r"^(--in-place|-\w*i)", t) for t in args):
        if head == "sed" and not any(t in ("-f", "--expression", "--file") or t.startswith(
                ("--expression=", "--file=")) for t in args + code):
            positional = positional[1:] if not code else positional  # the first word is the script
        return any(inside(t) for t in positional)
    if head == "find" and any(t in ("-delete", "-exec", "-execdir", "-ok", "-okdir") for t in args):
        if any(inside(t) for t in positional):
            return True
        named = ("-name", "-iname", "-path", "-ipath", "-wholename", "-regex", "-iregex", "-prune")
        return "-delete" in args and not any(t in named for t in args) and any(
            ancestor(t) for t in args if not t.startswith(("-", "!", "(")))
    if head == "git":
        return git_wipes_state(args, ancestor)
    if head in ("make", "gmake"):  # runs in the folder (`make -C .lucid-lab x`) or builds a target in it
        return inside(".") or any(inside(t) for t in positional)
    if head in INLINE_CODE and any(STATE_WORD.search(text) for text in code + bodies + positional[:1 if head.endswith("awk") else 0]):
        return True  # such a program cannot be traced; any mention of the folder counts as a write
    if RUNNERS.match(head):
        if any(inside(t) for t in positional + stdin):
            return True
        if not (code or bodies or positional or stdin):  # code piped in from another segment
            return STATE_WORD.search(command) is not None and WRITE_CODE.search(command) is not None
        return any(names_state(text, root, cwd, head.startswith("python")) and WRITE_CODE.search(text)
                   for text in code + bodies)
    return False


def shell_patch_writes_state(command, root, cwd):
    """True if a shell command runs `apply_patch` with a patch that names a path inside the gate's state folder.
    Codex runs apply_patch from a shell too (`apply_patch <<'EOF'`, `["apply_patch", patch]`, `bash -lc ...`), where
    the patch text sits inside the command. A `cd` in the command may move the patch's base, so each `cd` target
    is tried as well as the event cwd."""
    if not re.search(r"\bapply_?patch\b", command):
        return False
    state = os.path.realpath(_state_path(root))
    bases = [cwd] + [os.path.join(cwd, os.path.expanduser(m.strip("'\"")))
                     for m in re.findall(r"\bcd\s+(\S+)", command)]
    for target in SHELL_PATCH_TARGET.findall(command):
        for base in bases:
            path = os.path.realpath(os.path.join(base, os.path.expanduser(target.strip())))
            if path == state or path.startswith(state + os.sep):
                return True
    return False


def writes_legacy_state(event, root):
    """True if a tool call writes into the pre-rename state folder. `migrate` moves that folder into the gate's,
    so a file forged there would become gate state. A shell command is checked with the old name read as the new."""
    tool = event.get("tool_name", "")
    data = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    cwd = event.get("cwd") or root
    if tool == "Bash":
        command = str(data.get("command", ""))
        if not (LEGACY_STATE_WORD.search(command) or LEGACY_STATE_WORD.search(cwd)):
            return False
        command, cwd = (LEGACY_STATE_WORD.sub(STATE_DIR, text) for text in (command, cwd))
        return writes_state(command, root, cwd) or shell_patch_writes_state(command, root, cwd)
    if tool == "apply_patch":
        targets = [target.strip() for _, target in PATCH_TARGET.findall(str(data.get("command", "")))]
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        targets = [str(data.get("file_path") or data.get("notebook_path") or "")]
    else:
        return False
    legacy = os.path.realpath(os.path.join(root, ".mycelium-extra"))
    for target in targets:
        path = os.path.realpath(os.path.join(cwd, target))
        if path == legacy or path.startswith(legacy + os.sep):
            return True
    return False
