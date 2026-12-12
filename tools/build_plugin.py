"""Zip the chat skills into one plugin file staff can upload to Claude.

The skills in .claude/skills stay the only copy; rerun this after changing one.
unique-people-by-zip is left out on purpose: visit data must not be uploaded to chat.
"""
import json
import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = ["monthly-reports-menu", "partner-report-review", "missing-report-follow-up"]
MANIFEST = {
    "name": "mcfb-reports",
    "version": "0.1.0",
    "description": "Check monthly partner reports and follow up on missing ones. Staff review everything.",
}


def build(out=os.path.join(ROOT, "dist", "mcfb-reports.zip")):
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(".claude-plugin/plugin.json", json.dumps(MANIFEST, indent=2))
        for skill in SKILLS:
            top = os.path.join(ROOT, ".claude", "skills", skill)
            if not os.path.isfile(os.path.join(top, "SKILL.md")):
                raise SystemExit("Missing SKILL.md for " + skill)
            for folder, dirs, files in os.walk(top):
                dirs[:] = sorted(d for d in dirs if d != "__pycache__")
                for name in sorted(files):
                    path = os.path.join(folder, name)
                    inside = os.path.relpath(path, top).replace(os.sep, "/")
                    z.write(path, "skills/%s/%s" % (skill, inside))
    return out


if __name__ == "__main__":
    print("Built " + build())
