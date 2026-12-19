"""Shim for the one data-contract checker, kept so existing commands and imports of this path work.

The implementation is `skills/data-contract-check/scripts/data_contract_check.py`. This path stays a
managed utility for Mycelium's hooks, so running it by path opens no post-action cycle:

    python3 skills/core/scripts/data_contract_check.py --contract contract.json
"""

import importlib.util
import os
import sys


def _implementation():
    """The checker beside this file; read from stdin (`llpy - ... < this file`) there is no __file__."""
    here = globals().get("__file__", "")
    if not os.path.isfile(here):  # "<stdin>"
        try:
            here = os.readlink("/proc/self/fd/0")  # Linux: the file that was redirected in
        except OSError:
            here = ""
    roots = [os.path.join(os.path.dirname(os.path.realpath(here)), "..", "..", "..")] if os.path.isfile(here) else []
    roots += [os.environ[k] for k in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT") if os.environ.get(k)]
    for root in roots:
        path = os.path.join(root, "skills", "data-contract-check", "scripts", "data_contract_check.py")
        if os.path.isfile(path):
            return path
    sys.exit("contract error: cannot locate the data-contract checker from here; run "
             "skills/data-contract-check/scripts/data_contract_check.py instead")


_IMPL = _implementation()
_spec = importlib.util.spec_from_file_location("lucid_lab_data_contract_check", _IMPL)
_module = importlib.util.module_from_spec(_spec)
_keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # never write into the plugin folder
try:
    _spec.loader.exec_module(_module)
finally:
    sys.dont_write_bytecode = _keep

if __name__ == "__main__":
    sys.exit(_module.main())
# `import data_contract_check` gets the implementation itself; a loader that keeps this module sees its names.
globals().update((k, v) for k, v in vars(_module).items() if not k.startswith("__"))
sys.modules[__name__] = _module
