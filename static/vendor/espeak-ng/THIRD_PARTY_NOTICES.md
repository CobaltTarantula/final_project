# Third-party speech engine

This folder vendors eSpeak NG WebAssembly v0.1.1 artifacts from
[classical-cat-dh-lab/espeak-ng-wasm](https://github.com/classical-cat-dh-lab/espeak-ng-wasm/releases/tag/v0.1.1).
The WebAssembly engine is based on eSpeak NG 1.52.0, upstream commit
`4870adfa25b1a32b4361592f1be8a40337c58d6c`.

eSpeak NG is licensed under GPL-3.0. The accompanying `LICENSE` file contains
the license text. Corresponding source and reproducible build instructions are
available in the upstream repositories:

- [eSpeak NG source](https://github.com/espeak-ng/espeak-ng/tree/4870adfa25b1a32b4361592f1be8a40337c58d6c)
- [WebAssembly driver and build source](https://github.com/classical-cat-dh-lab/espeak-ng-wasm/tree/v0.1.1)

The release artifacts were checked against the SHA-256 values in the release
manifest and `sha256sums.txt`. `faeric-ipa.json` is this application's own IPA
mapping and is not part of the upstream release.
