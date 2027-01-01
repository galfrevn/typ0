# Cohort development report

Results cover 1800 actual first-parent changes across six preregistered public projects at `ab97d11`. Each project has 301 revisions and 300 changes. All projects have zero missing revisions.

A chronological ledger produced by `cohort.py` has `--ledger` SHA256 `80b9d4a36008413a5b203600fa9eaa3cc123af6bb50c1e684fddbdce1a64beeb`.

## Source and test paths

Threshold columns hold revision indices. `Source paths by 3` is a count. Residuals are positive revisions strictly after the eighth positive and are optimistic upper bounds only.

| Project | Revs | Chg | Miss | Pos | Rev at pos 3 | Source paths by 3 | Rev at pos 8 | Resid after 8 | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| click | 301 | 300 | 0 | 113 | 11 | 12 | 41 | 105 | optimistic upper bound |
| httpie | 301 | 300 | 0 | 48 | 27 | 9 | 36 | 40 | optimistic upper bound |
| fd | 301 | 300 | 0 | 27 | 32 | 9 | 141 | 19 | optimistic upper bound |
| ripgrep | 301 | 300 | 0 | 34 | 16 | 4 | 47 | 26 | optimistic upper bound |
| jq | 301 | 300 | 0 | 7 | 97 | 12 | insufficient | insufficient | insufficient follow-up |
| github | 301 | 300 | 0 | 97 | 19 | 5 | 24 | 89 | optimistic upper bound |

## Nonzero manifest and lock pairs

Manifest and lock proxies do not claim distinct dependency values. The third and eighth positives are used without claiming distinct values.

| Project | Pair | Pos | Rev at pos 3 | Rev at pos 8 | Resid after 8 | Status |
| --- | --- | --- | --- | --- | --- | --- |
| click | manifest+lock uv | 19 | 122 | 182 | 11 | optimistic upper bound |
| fd | manifest+lock cargo | 89 | 9 | 18 | 81 | optimistic upper bound |
| ripgrep | manifest+lock cargo | 9 | 117 | 206 | 1 | optimistic upper bound |
| github | manifest+lock go | 82 | 4 | 28 | 74 | optimistic upper bound |

## Zero and insufficient manifest pairs

Every listed pair has zero positives and insufficient follow-up.

| Project | Zero pairs |
| --- | --- |
| click | cargo, go, poetry, pipenv |
| httpie | cargo, go, poetry, uv, pipenv |
| fd | go, poetry, uv, pipenv |
| ripgrep | go, poetry, uv, pipenv |
| jq | cargo, go, poetry, uv, pipenv |
| github | cargo, poetry, uv, pipenv |

## Supplemental post-hoc direct version obligations

This narrower direct-obligation view is descriptive and post-hoc. Schema windows use observed signatures and preserve chronological revision indices. `Missing` and `Unsup` are observations, not change counts, and they do not alter change counts or chronology.

`W3 d/r` counts distinct positive targets over the first qualifying three positive revisions with at least two target values. `W8 r/d` starts there and includes up to five later positive revisions. `Resid` counts later positive revisions and is an optimistic residual bound, not measured labor. Multiple required targets can share one revision.

| Project | Schema signature | Range | Chg | PosRev | PosObl | Distinct | Missing | Unsup | W3 d/r | W8 r/d | Resid |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fd | cargo-lock-v3 | 0-113 | 114 | 37 | 37 | 37 | 0 | 13 | 3/3 | 8/8 | 29 |
| fd | cargo-lock-v4 | 114-299 | 186 | 21 | 22 | 22 | 2 | 6 | 3/4 | 8/9 | 13 |
| ripgrep | cargo-lock-v3 | 0-44 | 45 | 0 | 0 | 0 | 0 | 45 | 0/0 | 0/0 | 0 |
| ripgrep | cargo-lock-v4 | 45-299 | 255 | 2 | 3 | 3 | 1 | 473 | 0/0 | 0/0 | 0 |
| github | go-mod-go1.26.0 | 0-87 | 88 | 22 | 23 | 23 | 0 | 0 | 3/3 | 8/9 | 14 |
| github | go-mod-go1.27.0 | 88-268 | 181 | 43 | 48 | 48 | 0 | 0 | 3/3 | 8/8 | 35 |
| github | go-mod-go1.27.3 | 269-299 | 31 | 11 | 13 | 13 | 0 | 0 | 3/5 | 8/10 | 3 |

Cargo targets use literal version text. A bare semver is a textual lower-bound coincidence, not exact. Only a leading `=` is exact. Only changes to existing dependencies are counted. Added or removed dependencies are outside this estimand. Rows with unknown schema signatures are excluded from schema windows and remain in the ledger with missing and unsupported counts.

Residual counts by schema are an optimistic bound. Zero residuals are observed values, not evidence of complete automation.

## Generator options

The supplied protocol records exact validated patch replay, a script generated once from the same demonstrations, an existing project generator or manual generator, and frozen synthesized programs. The comparison baseline disables synthesis and learned derivatives. Cargo and Go generators are expected for the relevant Rust and Go projects but are not proven installed. Static repository files provide no availability evidence. No synthesis was performed for this cohort.

## Limits

- The bare Git path scan is read-only and does not read file contents. Supplemental `lockstep.py` reads root manifest and lockfile blobs locally. It does not read source files or messages. Neither writes files.
- History is first-parent only and capped at 301 revisions per project.
- Source and test counts and manifest plus lock counts are path descriptors only.
- Distinct paths are not parameter values. Manifest pair results do not claim distinct dependency values.
- Unsupported and missing entries are observations, not change counts or semantic findings.
- No inference is made about intent, corrections, independence, natural negatives, compatible schemas, generator availability, activation, costs, promotion, or realized return.
- Direct version results provide no semantic certification and no promotion decision.
- No recommendation is drawn from aggregate statistics.
- Manual review remains necessary to verify source and test intent, generator behavior, and the lack of a known return by any schema.

## Reproduction

The pins use public GitHub URLs and the supplied commits.

| Project directory | Public URL | Commit |
| --- | --- | --- |
| click.git | https://github.com/pallets/click.git | `fb0a8e1a6283e5267478120a6cc0a01909fff3b0` |
| httpie.git | https://github.com/httpie/cli.git | `5b604c37c6c67e18e7c3e9aee6c88a8c22b98345` |
| fd.git | https://github.com/sharkdp/fd.git | `5affead914165b146cfc7d2e0a8a571906e6c892` |
| ripgrep.git | https://github.com/BurntSushi/ripgrep.git | `496a9db8afade4e21334133af92fabff15f7cf4e` |
| jq.git | https://github.com/jqlang/jq.git | `d5574cd7ce3ce9b0705c30246cdab317aa0b35e2` |
| github.git | https://github.com/cli/cli.git | `fea3a83c6647560cbab9245ac8c3056a7c78e646` |

From the checkout root create `build/cohort` and fetch only the pinned commits without checkout in a subshell.

mkdir -p build/cohort
(
  cd build/cohort
  git init --bare click.git
  git -C click.git fetch --depth=301 --no-tags https://github.com/pallets/click.git fb0a8e1a6283e5267478120a6cc0a01909fff3b0

  git init --bare httpie.git
  git -C httpie.git fetch --depth=301 --no-tags https://github.com/httpie/cli.git 5b604c37c6c67e18e7c3e9aee6c88a8c22b98345

  git init --bare fd.git
  git -C fd.git fetch --depth=301 --no-tags https://github.com/sharkdp/fd.git 5affead914165b146cfc7d2e0a8a571906e6c892

  git init --bare ripgrep.git
  git -C ripgrep.git fetch --depth=301 --no-tags https://github.com/BurntSushi/ripgrep.git 496a9db8afade4e21334133af92fabff15f7cf4e

  git init --bare jq.git
  git -C jq.git fetch --depth=301 --no-tags https://github.com/jqlang/jq.git d5574cd7ce3ce9b0705c30246cdab317aa0b35e2

  git init --bare github.git
  git -C github.git fetch --depth=301 --no-tags https://github.com/cli/cli.git fea3a83c6647560cbab9245ac8c3056a7c78e646
)

Build outputs with the supplied entry points and check the cohort ledger hash.

python3 -I -B tools/alpha/cohort.py build/cohort
python3 -I -B tools/alpha/lockstep.py build/cohort
python3 -I -B tools/alpha/cohort.py build/cohort --ledger | shasum -a 256

Compare the cohort `--ledger` SHA256 with `80b9d4a36008413a5b203600fa9eaa3cc123af6bb50c1e684fddbdce1a64beeb`.
