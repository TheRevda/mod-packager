import argparse
import json
from .package import load, build, verify, PackageError


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check asset manifests and create reproducible mod release archives.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    check.add_argument("manifest")
    create = commands.add_parser("build")
    create.add_argument("manifest")
    create.add_argument("output")
    inspect = commands.add_parser("verify")
    inspect.add_argument("archive")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            pack, _ = load(args.manifest)
            result = {"id": pack["id"], "version": pack["version"], "assets": len(pack["assets"]), "valid": True}
        elif args.command == "build":
            result = build(args.manifest, args.output)
        else:
            result = verify(args.archive)
        print(json.dumps(result, indent=2))
        return 0
    except (PackageError, OSError) as error:
        parser.exit(2, f"error: {error}\n")
