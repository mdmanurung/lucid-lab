"""handoff-resume chain: request, stop block, arm, stamp, resume in another session, once."""
import json, os, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.join(HERE, "..", "resume_run.py")


def run(cwd, *args, event=None):
    out = subprocess.run([sys.executable, RUN, *args], cwd=cwd, input=json.dumps(event or {}),
                         capture_output=True, text=True)
    return out.returncode, out.stdout.strip()


def hook(cwd, kind, **event):
    event.setdefault("cwd", cwd)
    code, out = run(cwd, "--hook", kind, event=event)
    return json.loads(out) if out else {}


class Chain(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", self.d])
        self.d = os.path.realpath(self.d)

    def write(self, text="# Handoff\n\n## Next action\nrun x\n"):
        open(os.path.join(self.d, "HANDOFF.md"), "w").write(text)

    def test_silent_without_marker(self):
        self.assertEqual(hook(self.d, "stop", session_id="a"), {})
        self.assertEqual(hook(self.d, "prompt", session_id="b"), {})

    def request(self, sid="a"):
        run(self.d, "request")
        hook(self.d, "post", session_id=sid, tool_input={"command": "sh py.sh resume_run.py request"})

    def test_full_chain(self):
        self.request()
        self.assertEqual(hook(self.d, "stop", session_id="other"), {})  # another session is not held
        self.assertEqual(hook(self.d, "stop", session_id="a")["decision"], "block")  # no HANDOFF.md yet
        self.assertEqual(hook(self.d, "stop", session_id="a", stop_hook_active=True), {})  # no loop
        time.sleep(0.05); self.write()
        self.assertEqual(hook(self.d, "stop", session_id="a")["decision"], "block")  # written, not armed
        self.assertEqual(run(self.d, "arm")[0], 0)
        self.assertIn("systemMessage", hook(self.d, "stop", session_id="a"))
        self.assertEqual(hook(self.d, "prompt", session_id="a"), {})  # arming session: no resume
        out = hook(self.d, "prompt", session_id="b")
        self.assertIn("Read HANDOFF.md", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(hook(self.d, "prompt", session_id="c"), {})  # delivered once
        self.assertEqual(hook(self.d, "prompt", session_id="b"), {})  # no repeat in b
        hook(self.d, "stop", session_id="b")  # b ended its first turn: marker gone
        self.assertEqual(run(self.d, "status")[1], "no marker")

    def test_documented_ll_command_records_the_owner(self):
        for command in ("hooks/ll handoff request", 'cd x && "/p/hooks/ll" handoff request'):
            run(self.d, "request")
            hook(self.d, "post", session_id="a", tool_input={"command": command})
            self.assertEqual(hook(self.d, "stop", session_id="a").get("decision"), "block", command)

    def test_unknown_verb_exits_2(self):
        self.assertEqual(run(self.d, "bogus")[0], 2)
        code, out = run(self.d, "--help")
        self.assertEqual(code, 0)
        self.assertIn("usage: ll handoff", out)

    def test_no_session_id_does_nothing(self):
        self.request(); self.write(); run(self.d, "arm")
        self.assertEqual(hook(self.d, "prompt"), {})
        self.assertEqual(hook(self.d, "stop"), {})

    def test_stale_request_stops_holding(self):
        self.request()
        p = os.path.join(self.d, ".lucid-lab", "resume.json")
        d = json.load(open(p)); d["requested"] = 1; json.dump(d, open(p, "w"))
        self.assertEqual(hook(self.d, "stop", session_id="a"), {})

    def test_arm_refuses(self):
        self.assertEqual(run(self.d, "arm")[0], 1)  # no file
        self.write("# Handoff\nno section\n")
        self.assertEqual(run(self.d, "arm")[0], 1)

    def test_old_handoff_not_armed(self):
        run(self.d, "request"); self.write()
        os.utime(os.path.join(self.d, "HANDOFF.md"), (1, 1))
        self.assertEqual(run(self.d, "arm")[0], 1)

    def test_pending_plan_and_cancel(self):
        self.request(); self.write("# H\n## Next action\nx\n## Pending plan\n- `abc`\n")
        run(self.d, "arm")
        text = hook(self.d, "prompt", session_id="b")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("pending plan", text)
        run(self.d, "cancel")
        self.assertEqual(hook(self.d, "prompt", session_id="b"), {})

    def test_unverified_receipt_nudge_on_handoff_and_clears_when_verified(self):
        os.makedirs(os.path.join(self.d, ".lucid-lab"), exist_ok=True)
        with open(os.path.join(self.d, ".lucid-lab", "receipts.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": 100, "paths": ["analysis/demo/code/01.py"], "plans": ["abcd1234"], "explore": False}) + "\n")
            fh.write(json.dumps({"ts": 110, "paths": ["analysis/demo/code/02.py"], "plans": ["abcd1234"], "explore": True}) + "\n")
        code, req_out = run(self.d, "request")
        self.assertEqual(code, 0)
        self.assertIn("Unverified: 1 receipt(s) for plan abcd1234", req_out)
        hook(self.d, "post", session_id="a", tool_input={"command": "hooks/ll handoff request"})
        time.sleep(0.05)
        self.write()
        code, arm_out = run(self.d, "arm")
        self.assertEqual(code, 0)
        self.assertIn("ll verify close abcd1234", arm_out)
        stop_reply = hook(self.d, "stop", session_id="a")
        self.assertIn("Unverified: 1 receipt(s)", stop_reply["systemMessage"])
        prompt_reply = hook(self.d, "prompt", session_id="b")
        self.assertIn("Unverified: 1 receipt(s)", prompt_reply["hookSpecificOutput"]["additionalContext"])

        # Writing provenance/verify-abcd1234.md clears the nudge
        prov = os.path.join(self.d, "analysis", "demo", "provenance")
        os.makedirs(prov, exist_ok=True)
        with open(os.path.join(prov, "verify-abcd1234.md"), "w", encoding="utf-8") as fh:
            fh.write("# Verified\n")
        _, req_after = run(self.d, "request")
        self.assertNotIn("Unverified:", req_after)


if __name__ == "__main__":
    unittest.main()
