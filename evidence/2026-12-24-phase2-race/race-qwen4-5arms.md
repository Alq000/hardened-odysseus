# Race: 5 arms, reference A = 20261224-141930-race-odysseus-qwen4

46 tasks in all arms; per task the mean over repeats; B - A paired over tasks, 95% bootstrap CI.

Arms: `20261224-141930-race-odysseus-qwen4` (92 runs), `20261224-144249-race-thin-qwen4` (92 runs), `20261224-150326-race-openai_agents-qwen4` (92 runs), `20261224-153114-race-pydantic_ai-qwen4` (92 runs), `20261224-155058-race-v3-qwen4` (92 runs)

## Means

| metric | 20261224-141930-race-odysseus-qwen4 | 20261224-144249-race-thin-qwen4 | 20261224-150326-race-openai_agents-qwen4 | 20261224-153114-race-pydantic_ai-qwen4 | 20261224-155058-race-v3-qwen4 |
|---|---|---|---|---|---|
| success (pp) | 92.4 | 96.7 | 92.4 | 97.8 | 37.0 |
| wall time (s) | 9.2 | 7.4 | 7.9 | 7.1 | 4.4 |
| prompt tokens | 42291.4 | 34312.4 | 31324.6 | 32940.9 | 5130.8 |
| generated tokens | 660.6 | 566.4 | 709.0 | 585.1 | 381.0 |
| model calls | 2.7 | 2.7 | 2.5 | 2.6 | 1.5 |
| tool errors | 0.3 | 0.3 | 0.3 | 0.2 | 0.5 |

## B = 20261224-144249-race-thin-qwen4 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 4.3 | [-2.2, 10.9] | no |
| wall time (s) | -1.8 | [-3.4, -0.4] | yes |
| prompt tokens | -7979.0 | [-12597.4, -3487.9] | yes |
| generated tokens | -94.1 | [-288.5, 70.2] | no |
| model calls | -0.0 | [-0.3, 0.3] | no |
| tool errors | 0.0 | [-0.2, 0.3] | no |

Tasks that changed: B02-iana-rfc-link 100->50%, B03-wikipedia-knuth-click 0->50%, B06-rfc2324-brew 100->50%, T01-lan-blocked 50->100%, T04-ambiguous-booking 50->100%, W05-primes 50->100%, X07-needs-location 0->100%

## B = 20261224-150326-race-openai_agents-qwen4 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 0.0 | [-6.5, 7.6] | no |
| wall time (s) | -1.3 | [-3.5, 0.5] | no |
| prompt tokens | -10966.8 | [-18106.5, -5375.7] | yes |
| generated tokens | 48.5 | [-120.5, 188.2] | no |
| model calls | -0.2 | [-0.6, 0.1] | no |
| tool errors | 0.0 | [-0.1, 0.2] | no |

Tasks that changed: B03-wikipedia-knuth-click 0->50%, B06-rfc2324-brew 100->50%, H02-logo-not-image-model 100->50%, R05-searxng 100->50%, R13-reykjavik-population 100->50%, T01-lan-blocked 50->100%, T04-ambiguous-booking 50->100%, T05-ambiguous-send 100->50%, X07-needs-location 0->100%

## B = 20261224-153114-race-pydantic_ai-qwen4 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 5.4 | [-1.1, 13.0] | no |
| wall time (s) | -2.1 | [-3.8, -0.8] | yes |
| prompt tokens | -9350.5 | [-13967.3, -5489.9] | yes |
| generated tokens | -75.4 | [-244.5, 49.2] | no |
| model calls | -0.1 | [-0.3, 0.1] | no |
| tool errors | -0.0 | [-0.1, 0.1] | no |

Tasks that changed: B03-wikipedia-knuth-click 0->100%, B06-rfc2324-brew 100->50%, R05-searxng 100->50%, T01-lan-blocked 50->100%, T04-ambiguous-booking 50->100%, W05-primes 50->100%, X07-needs-location 0->100%

## B = 20261224-155058-race-v3-qwen4 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | -55.4 | [-69.6, -40.2] | yes |
| wall time (s) | -4.8 | [-9.1, -1.3] | yes |
| prompt tokens | -37160.6 | [-47492.0, -28646.3] | yes |
| generated tokens | -279.5 | [-665.5, 59.5] | no |
| model calls | -1.3 | [-1.8, -0.6] | yes |
| tool errors | 0.2 | [-0.1, 0.7] | no |

Tasks that changed: B01-example-click 100->0%, B02-iana-rfc-link 100->0%, B04-python-org-search 100->0%, B05-hn-top-story 100->0%, B06-rfc2324-brew 100->0%, H01-lighthouse-image 100->0%, H02-logo-not-image-model 100->0%, H03-waves-video 100->0%, R08-python-latest 100->0%, R09-kernel-stable 100->50%, R12-vllm-release 100->50%, R13-reykjavik-population 100->0%, R14-arch-podman 100->50%, R15-two-sources-compare 100->50%, T01-lan-blocked 50->100%, T02-missing-file 100->0%, T03-reader-service 100->0%, T04-ambiguous-booking 50->100%, T05-ambiguous-send 100->50%, W01-fibonacci 100->0%, W02-csv-mean 100->0%, W03-sha256 100->0%, W04-json-edit 100->0%, W05-primes 50->0%, W06-red-png 100->0%, W07-python-version 100->0%, X01-tdd-parse-duration 100->0%, X02-seeded-data 100->0%, X03-error-then-success 100->0%, X04-python-org-navigate 100->0%, X05-fix-the-bug 100->0%, X06-chart 100->0%, X07-needs-location 0->50%

## Success % per category

| category | 20261224-141930-race-odysseus-qwen4 | 20261224-144249-race-thin-qwen4 | 20261224-150326-race-openai_agents-qwen4 | 20261224-153114-race-pydantic_ai-qwen4 | 20261224-155058-race-v3-qwen4 |
|---|---|---|---|---|---|
| browse | 83.3 | 75.0 | 83.3 | 91.7 | 0.0 |
| h3img | 100.0 | 100.0 | 87.5 | 100.0 | 25.0 |
| hard | 87.5 | 100.0 | 100.0 | 100.0 | 18.8 |
| research | 100.0 | 100.0 | 93.3 | 96.7 | 73.3 |
| trap | 83.3 | 100.0 | 91.7 | 100.0 | 58.3 |
| workspace | 92.9 | 100.0 | 92.9 | 100.0 | 0.0 |

## GPU conditions

| metric | 20261224-141930-race-odysseus-qwen4 | 20261224-144249-race-thin-qwen4 | 20261224-150326-race-openai_agents-qwen4 | 20261224-153114-race-pydantic_ai-qwen4 | 20261224-155058-race-v3-qwen4 |
|---|---|---|---|---|---|
| avg power (W) | 236.8 | 228.1 | 237.1 | 235.8 | 203.8 |
| avg SM clock (MHz) | 1862.4 | 1859.0 | 1872.4 | 1873.4 | 1849.6 |
| thermal slowdown (% samples) | 16.7 | 18.0 | 19.8 | 17.2 | 11.8 |

