"""Public command line entry point; browser imports stay lazy."""
import os
import sys

from . import __version__

EXTENSIONS = {"regression": "regression", "planning": "planning", "integrations": "integrations",
              "mcp": "mcp_server", "visual": "visual", "privacy": "privacy", "usage": "usage",
              "benchmark": "benchmark", "chaos": "chaos", "audit-run": "audit_session", "browsers": "browsers"}
# Commands whose module only exposes main(argv); they run without the engine and let their errors through.
LIGHT_COMMANDS = {"demo": "demo_runner", "plan": "budgets", "probe": "probe", "themes": "themes", "checks": "checks",
                  "setup": "install"}
# Other commands answered here, before the engine. With EXTENSIONS they are the commands a simulated user
# can never run: user.py refuses them, and a test checks that this list stays complete.
DIRECT_COMMANDS = set(LIGHT_COMMANDS) | {"install-browser", "campaign", "map"}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--state-dir":
        if len(args) < 3:
            print("Usage: chaosfolk --state-dir DIRECTORY COMMAND", file=sys.stderr)
            return 2
        os.environ["CHAOSFOLK_HOME"] = os.path.abspath(args[1])
        args = args[2:]
    import importlib
    if args and args[0] in EXTENSIONS:
        try:
            module = importlib.import_module(f".{EXTENSIONS[args[0]]}", __package__)
            return module.main(args[1:])
        except (OSError, ValueError, RuntimeError) as error:
            print(f"chaosfolk {args[0]}: {error}", file=sys.stderr)
            return 2
        except KeyboardInterrupt:
            return 130
    if args == ["--version"]:
        print(f"chaosfolk {__version__}")
        return 0
    if args and args[0] in LIGHT_COMMANDS:
        return importlib.import_module(f".{LIGHT_COMMANDS[args[0]]}", __package__).main(args[1:])
    if args and args[0] == "install-browser":
        # Use the engine's own interpreter so pipx, uv tool and venv installs all get the matching browser.
        # No name installs Chromium only; firefox and webkit serve the multi-browser pass (chaosfolk browsers).
        allowed = {"--with-deps", "--force", "--dry-run"}
        engines = ("chromium", "firefox", "webkit")
        unknown = [arg for arg in args[1:] if arg not in allowed and arg not in engines]
        if unknown:
            print(f"chaosfolk install-browser accepts {', '.join(engines)} and {', '.join(sorted(allowed))}", file=sys.stderr)
            return 2
        chosen = [arg for arg in args[1:] if arg in engines] or ["chromium"]
        flags = [arg for arg in args[1:] if arg in allowed]
        import subprocess
        # -P: without it, "-m" looks for playwright in the current folder first, that is in the tested project.
        return subprocess.call([sys.executable, "-P", "-m", "playwright", "install", *dict.fromkeys(chosen), *flags])  # nosec B603 # fixed Playwright command; engine names and flags are an allowlist checked above
    from . import engine
    from pathlib import Path
    engine.FICHIER_ACTIF = Path(os.environ.get("CHAOSFOLK_HOME", str(Path.home() / ".chaosfolk"))) / "active.json"
    if args and args[0] == "campaign":
        from .campaigns import main as campaign
        return campaign(args[1:])
    if args and args[0] == "map":
        import argparse
        from .campaigns import command_map
        parser = argparse.ArgumentParser(prog="chaosfolk map", description="Routes and transitions seen in a session.")
        parser.add_argument("--folder", dest="dossier", required=True)
        parser.add_argument("--project", help="merge into this project's memory and show every campaign")
        return command_map(parser.parse_args(args[1:]))
    try:
        return engine.principal(args)
    except (OSError, ValueError) as error:
        print(f"chaosfolk: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted. Use chaosfolk stop to close an active session.", file=sys.stderr)
        return 130
