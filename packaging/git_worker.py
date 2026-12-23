"""Build out/main/oneCGit.js for a source checkout after npm ci --prefix ci --ignore-scripts."""
import os

from build import BASE, DESKTOP, ZCODE, bundle_git

MODULES = BASE / "ci/node_modules"
# Without pnpm there are no workspace links, so the imported ZCode packages are named here.
SOURCES = {
    "@zcode/shared": "shared/src/index.ts",
    "@zcode/model-option-map": "model-option-map/src/index.ts",
    "@zcode/session-control/contracts": "session-control/src/contract.ts",
}

if __name__ == "__main__":
    os.environ["NODE_PATH"] = str(MODULES)
    bundle_git(DESKTOP / "out/main/oneCGit.js",
               *(f"--alias:{name}={ZCODE / 'packages' / source}" for name, source in SOURCES.items()),
               modules=MODULES)
