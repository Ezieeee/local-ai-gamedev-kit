"""Install the MCP for Blender addon into Blender's user folder and enable it.

Run with the venv's Python:
    blender-mcp\\venv\\Scripts\\python.exe blender-mcp\\setup-blender-addon.py
Paid services (Hyper3D, Meshy, Tripo, Sketchfab, World Labs, fal) stay off: they are
off by default in the addon and nothing here turns them on. Telemetry stays off.
"""
import os
import sys

os.environ["BLENDERMCP_NO_UPDATE_CHECK"] = "1"
os.environ["BLENDER_MCP_DISABLE_TELEMETRY"] = "1"

from blender_mcp import addon_manager, setup_cli  # noqa: E402

result = addon_manager.install_addon()
print("install:", result.message)
if not result.success:
    sys.exit(1)

exes = setup_cli.find_blender_executables()
print("blender:", exes)
if not exes:
    print("Blender not found: enable the addon by hand (Edit > Preferences > Add-ons > MCP for Blender).")
    sys.exit(1)

module = os.path.splitext(os.path.basename(result.target_path))[0]
ok, message = setup_cli.enable_addon_headless(exes[-1], module)
print("enable:", ok, message)
sys.exit(0 if ok else 1)
