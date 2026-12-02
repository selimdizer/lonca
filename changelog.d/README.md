One file per PR: `<card number>.<added|changed|fixed|removed|security>.md` (a second one for the same card: `843-2.fixed.md`), holding Keep a Changelog bullets (`- ...`).
Any other file in this folder (a `.gitkeep`, say) fails `changelog-build --check`; only this README is skipped.
Do not edit `CHANGELOG.md`; the release step folds these files into it (see CONTRIBUTING.md).
