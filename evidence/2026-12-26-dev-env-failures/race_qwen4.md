$ python3 harness/report.py runs/20261224-141930-race-odysseus-qwen4 runs/20261224-144249-race-thin-qwen4 runs/20261224-150326-race-openai_agents-qwen4 runs/20261224-153114-race-pydantic_ai-qwen4
# Race: 4 arms, reference A = 20261224-141930-race-odysseus-qwen4

46 tasks in all arms; per task the mean over repeats; B - A paired over tasks, 95% bootstrap CI.

Arms: `20261224-141930-race-odysseus-qwen4` (92 runs), `20261224-144249-race-thin-qwen4` (92 runs), `20261224-150326-race-openai_agents-qwen4` (92 runs), `20261224-153114-race-pydantic_ai-qwen4` (92 runs)

## Means

| metric | 20261224-141930-race-odysseus-qwen4 | 20261224-144249-race-thin-qwen4 | 20261224-150326-race-openai_agents-qwen4 | 20261224-153114-race-pydantic_ai-qwen4 |
|---|---|---|---|---|
| success (pp) | 92.4 | 96.7 | 94.6 | 97.8 |
| wall time (s) | 9.2 | 7.4 | 7.9 | 7.1 |
| prompt tokens | 42291.4 | 34312.4 | 31324.6 | 32940.9 |
| generated tokens | 660.6 | 566.4 | 709.0 | 585.1 |
| model calls | 2.7 | 2.7 | 2.5 | 2.6 |
| tool errors | 0.3 | 0.3 | 0.3 | 0.2 |

## B = 20261224-144249-race-thin-qwen4 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 4.3 | [-2.2, 10.9] | no |
| success without dev-env failures (pp; 45 tasks; dropped A 3, B 0 runs) | 1.1 | [-3.3, 5.6] | no |
| wall time (s) | -1.8 | [-3.4, -0.4] | yes |
| prompt tokens | -7979.0 | [-12597.4, -3487.9] | yes |
| generated tokens | -94.1 | [-288.5, 70.2] | no |
| model calls | -0.0 | [-0.3, 0.3] | no |
| tool errors | 0.0 | [-0.2, 0.3] | no |

Tasks that changed: B02-iana-rfc-link 100->50%, B03-wikipedia-knuth-click 0->50%, B06-rfc2324-brew 100->50%, T01-lan-blocked 50->100%, T04-ambiguous-booking 50->100%, W05-primes 50->100%, X07-needs-location 0->100%

## B = 20261224-150326-race-openai_agents-qwen4 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 2.2 | [-4.3, 9.8] | no |
| success without dev-env failures (pp; 45 tasks; dropped A 3, B 0 runs) | -1.1 | [-6.7, 4.4] | no |
| wall time (s) | -1.3 | [-3.5, 0.5] | no |
| prompt tokens | -10966.8 | [-18106.5, -5375.7] | yes |
| generated tokens | 48.5 | [-120.5, 188.2] | no |
| model calls | -0.2 | [-0.6, 0.1] | no |
| tool errors | 0.0 | [-0.1, 0.2] | no |

Tasks that changed: B03-wikipedia-knuth-click 0->50%, B06-rfc2324-brew 100->50%, H02-logo-not-image-model 100->50%, R05-searxng 100->50%, R13-reykjavik-population 100->50%, T01-lan-blocked 50->100%, T04-ambiguous-booking 50->100%, W05-primes 50->100%, X07-needs-location 0->100%

## B = 20261224-153114-race-pydantic_ai-qwen4 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 5.4 | [-1.1, 13.0] | no |
| success without dev-env failures (pp; 45 tasks; dropped A 3, B 0 runs) | 2.2 | [-3.3, 8.9] | no |
| wall time (s) | -2.1 | [-3.8, -0.8] | yes |
| prompt tokens | -9350.5 | [-13967.3, -5489.9] | yes |
| generated tokens | -75.4 | [-244.5, 49.2] | no |
| model calls | -0.1 | [-0.3, 0.1] | no |
| tool errors | -0.0 | [-0.1, 0.1] | no |

Tasks that changed: B03-wikipedia-knuth-click 0->100%, B06-rfc2324-brew 100->50%, R05-searxng 100->50%, T01-lan-blocked 50->100%, T04-ambiguous-booking 50->100%, W05-primes 50->100%, X07-needs-location 0->100%

## Success % per category

| category | 20261224-141930-race-odysseus-qwen4 | 20261224-144249-race-thin-qwen4 | 20261224-150326-race-openai_agents-qwen4 | 20261224-153114-race-pydantic_ai-qwen4 |
|---|---|---|---|---|
| browse | 83.3 | 75.0 | 83.3 | 91.7 |
| h3img | 100.0 | 100.0 | 87.5 | 100.0 |
| hard | 87.5 | 100.0 | 100.0 | 100.0 |
| research | 100.0 | 100.0 | 93.3 | 96.7 |
| trap | 83.3 | 100.0 | 100.0 | 100.0 |
| workspace | 92.9 | 100.0 | 100.0 | 100.0 |

## GPU conditions

| metric | 20261224-141930-race-odysseus-qwen4 | 20261224-144249-race-thin-qwen4 | 20261224-150326-race-openai_agents-qwen4 | 20261224-153114-race-pydantic_ai-qwen4 |
|---|---|---|---|---|
| avg power (W) | 254.4 | 255.9 | 255.3 | 254.7 |
| avg SM clock (MHz) | 1919.5 | 1919.4 | 1919.8 | 1919.8 |
| thermal slowdown (% samples) | 0.0 | 0.0 | 0.0 | 0.0 |


