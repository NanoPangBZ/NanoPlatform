# Upstream source

- Repository: https://github.com/easyeda/easyeda-cli-skill
- Commit: `0bbcd31e0903db6b4ca2db35129d8a68fea27bb0`
- License: Apache-2.0 (see `LICENSE`)
- Installation: repository-local Codex skill at `.agents/skills/easyeda-cli`.
- Upstream files are unmodified.

For this repository, use the skill to read EasyEDA Pro schematics and understand
their connections. The CLI supports opening `.eprj2`; confirm support with the
installed client's help before use. Work on a copy if opening may upgrade the
project format. Reading a schematic does not authorize editing it or running a
design review.

Detection without launching the client:

```powershell
& ./.agents/skills/easyeda-cli/scripts/detect-easyeda-cli.ps1 -NoProbe -Text
```

Actual CLI support requires client version 4.1.70 or later; installation of this
skill alone does not establish that the local client supports it.
