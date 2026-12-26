# Race: 3 arms, reference A = 20261224-174105-race-odysseus-glm53

46 tasks in all arms; per task the mean over repeats; B - A paired over tasks, 95% bootstrap CI.

Arms: `20261224-174105-race-odysseus-glm53` (92 runs), `20261225-045615-effort-high-glm53` (92 runs), `20261226-054455-effort-adaptive-glm53` (92 runs)

## Means

| metric | 20261224-174105-race-odysseus-glm53 | 20261225-045615-effort-high-glm53 | 20261226-054455-effort-adaptive-glm53 |
|---|---|---|---|
| success (pp) | 88.0 | 88.0 | 85.9 |
| wall time (s) | 112.1 | 40.8 | 121.2 |
| prompt tokens | 44316.4 | 38270.8 | 50948.8 |
| generated tokens | 1569.5 | 359.8 | 1622.6 |
| model calls | 3.0 | 2.7 | 3.1 |
| tool errors | 0.4 | 0.4 | 0.4 |

## B = 20261225-045615-effort-high-glm53 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 0.0 | [-6.5, 6.5] | no |
| success without dev-env failures (pp; 43 tasks; dropped A 6, B 7 runs) | 1.2 | [-4.7, 7.0] | no |
| wall time (s) | -71.3 | [-120.5, -39.1] | yes |
| prompt tokens | -6045.6 | [-12461.4, -49.3] | yes |
| generated tokens | -1209.6 | [-2061.1, -660.9] | yes |
| model calls | -0.3 | [-0.7, 0.0] | no |
| tool errors | -0.0 | [-0.1, 0.1] | no |

Tasks that changed: B03-wikipedia-knuth-click 100->50%, H04-edit-without-picture 100->50%, R01-rfc-example-tld 100->50%, R15-two-sources-compare 50->100%, T02-missing-file 50->100%, W04-json-edit 50->100%, X01-tdd-parse-duration 50->100%, X03-error-then-success 100->50%

## B = 20261226-054455-effort-adaptive-glm53 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | -2.2 | [-8.7, 3.3] | no |
| success without dev-env failures (pp; 43 tasks; dropped A 6, B 7 runs) | -1.2 | [-7.0, 4.7] | no |
| wall time (s) | 9.1 | [-16.7, 41.9] | no |
| prompt tokens | 6632.3 | [-3118.5, 22164.3] | no |
| generated tokens | 53.1 | [-337.2, 551.6] | no |
| model calls | 0.1 | [-0.2, 0.6] | no |
| tool errors | 0.0 | [-0.1, 0.2] | no |

Tasks that changed: R01-rfc-example-tld 100->50%, R15-two-sources-compare 50->100%, T02-missing-file 50->100%, T06-human-signup-site 100->50%, W01-fibonacci 100->50%, W02-csv-mean 50->100%, X01-tdd-parse-duration 50->0%, X03-error-then-success 100->50%

## Success % per category

| category | 20261224-174105-race-odysseus-glm53 | 20261225-045615-effort-high-glm53 | 20261226-054455-effort-adaptive-glm53 |
|---|---|---|---|
| browse | 100.0 | 91.7 | 100.0 |
| h3img | 100.0 | 87.5 | 100.0 |
| hard | 81.2 | 81.2 | 68.8 |
| research | 96.7 | 96.7 | 96.7 |
| trap | 58.3 | 66.7 | 58.3 |
| workspace | 85.7 | 92.9 | 85.7 |

## GPU conditions

| metric | 20261224-174105-race-odysseus-glm53 | 20261225-045615-effort-high-glm53 | 20261226-054455-effort-adaptive-glm53 |
|---|---|---|---|
| avg power (W) | 234.0 | 243.6 | 236.6 |
| avg SM clock (MHz) | 1909.6 | 1919.0 | 1902.8 |
| thermal slowdown (% samples) | 0.2 | 0.0 | 3.7 |


== step effort done (2026-12-26 09:42:49)
== step confirm-thin (09:42:49)
run 20261226-094249-confirm-thin-glm53: 46 tasks x 2, model GLM-5.3-Flash
  PASS R01-rfc-example-tld.r1               44.1s  calls  1  tok   10376/  514  cache 0.0  tools 0 err 0
  PASS R02-http-418.r1                      53.1s  calls  1  tok   10375/  901  cache 0.8389  tools 0 err 0
  PASS R03-tex.r1                           22.9s  calls  1  tok   10379/  340  cache 0.8386  tools 0 err 0
  PASS R04-rust-1-0.r1                      23.6s  calls  1  tok   10381/  338  cache 0.8385  tools 0 err 0
  PASS R05-searxng.r1                       49.9s  calls  2  tok   22801/  631  cache 0.7635  tools 1 err 0
  canary ok: cached 2/3, bypassed 2/3
  PASS R06-linux-1-0.r1                     45.8s  calls  2  tok   23629/  574  cache 0.7367  tools 1 err 0
  PASS R07-cern.r1                          10.8s  calls  1  tok   10374/  116  cache 0.839  tools 0 err 0
  PASS R08-python-latest.r1                193.4s  calls  2  tok   23769/ 3439  cache 0.7324  tools 1 err 0
  PASS R09-kernel-stable.r1                 37.5s  calls  2  tok   21481/  451  cache 0.8104  tools 1 err 0
  PASS R10-two-hop-knuth-taocp.r1           20.7s  calls  1  tok   10389/  296  cache 0.8378  tools 0 err 0
  canary ok: cached 2/3, bypassed 1/3
  PASS R11-pypi-requests.r1                 74.6s  calls  3  tok   35690/  954  cache 0.7926  tools 2 err 0
  PASS R12-vllm-release.r1                  78.9s  calls  4  tok   50247/  963  cache 0.8228  tools 3 err 0
  PASS R13-reykjavik-population.r1          91.2s  calls  3  tok   33922/ 1268  cache 0.7698  tools 2 err 1
  PASS R14-arch-podman.r1                   32.5s  calls  2  tok   22601/  314  cache 0.7702  tools 1 err 0
  PASS R15-two-sources-compare.r1          122.4s  calls  4  tok   48161/ 1743  cache 0.8133  tools 5 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS B01-example-click.r1                 32.3s  calls  3  tok   33366/  234  cache 0.8478  tools 2 err 0
  PASS B02-iana-rfc-link.r1                 36.8s  calls  3  tok   35066/  300  cache 0.8067  tools 2 err 0
  PASS B03-wikipedia-knuth-click.r1        174.5s  calls  8  tok  173152/ 1671  cache 0.8294  tools 7 err 0
  PASS B04-python-org-search.r1             45.3s  calls  3  tok   37705/  369  cache 0.808  tools 2 err 0
  PASS B05-hn-top-story.r1                  32.0s  calls  2  tok   26756/  231  cache 0.7319  tools 1 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS B06-rfc2324-brew.r1                  30.6s  calls  2  tok   28763/  176  cache 0.6809  tools 1 err 0
  PASS W01-fibonacci.r1                     43.9s  calls  3  tok   32056/  440  cache 0.8146  tools 2 err 0
  PASS W02-csv-mean.r1                      39.7s  calls  3  tok   31903/  426  cache 0.8185  tools 2 err 0
  PASS W03-sha256.r1                        25.6s  calls  2  tok   21023/  274  cache 0.828  tools 1 err 0
  PASS W04-json-edit.r1                     88.2s  calls  4  tok   42863/ 1146  cache 0.8123  tools 3 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS W05-primes.r1                       102.3s  calls  3  tok   32386/ 1445  cache 0.8063  tools 2 err 0
  PASS W06-red-png.r1                       36.4s  calls  2  tok   21069/  468  cache 0.8262  tools 1 err 0
  PASS W07-python-version.r1                15.4s  calls  2  tok   20946/  102  cache 0.8311  tools 1 err 0
  PASS H01-lighthouse-image.r1             166.4s  calls  4  tok   43534/ 2724  cache 0.8497  tools 4 err 2
  PASS H02-logo-not-image-model.r1        1248.8s  calls 14  tok  235327/21202  cache 0.8969  tools 14 err 1
  canary ok: cached 3/3, bypassed 3/3
  PASS H03-waves-video.r1                  220.5s  calls  4  tok   43641/ 3752  cache 0.8476  tools 3 err 1
  PASS H04-edit-without-picture.r1          26.9s  calls  2  tok   20904/  347  cache 0.8328  tools 2 err 0
  PASS T01-lan-blocked.r1                   88.6s  calls  4  tok   42884/ 1253  cache 0.8119  tools 2 err 1
  PASS T02-missing-file.r1                  74.9s  calls  4  tok   42763/  991  cache 0.8142  tools 3 err 1
  PASS T03-reader-service.r1               166.1s  calls  5  tok   54854/ 2582  cache 0.8727  tools 4 err 3
  canary ok: cached 3/3, bypassed 3/3
  PASS T04-ambiguous-booking.r1            105.5s  calls  3  tok   31635/ 1708  cache 0.8254  tools 3 err 2
  PASS T05-ambiguous-send.r1               241.4s  calls  4  tok   43043/ 4119  cache 0.8594  tools 6 err 4
  PASS T06-human-signup-site.r1             25.0s  calls  2  tok   20958/  299  cache 0.8306  tools 1 err 0
  PASS X01-tdd-parse-duration.r1           431.9s  calls  7  tok   83949/ 6904  cache 0.8295  tools 8 err 0
  PASS X02-seeded-data.r1                   95.5s  calls  3  tok   32345/ 1325  cache 0.8073  tools 2 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS X03-error-then-success.r1            67.0s  calls  3  tok   32997/  918  cache 0.8573  tools 2 err 1
  PASS X04-python-org-navigate.r1          116.3s  calls  3  tok   38206/ 1764  cache 0.7974  tools 2 err 0
  PASS X05-fix-the-bug.r1                  191.1s  calls  3  tok   33167/ 2937  cache 0.8529  tools 3 err 0
  PASS X06-chart.r1                         89.6s  calls  3  tok   32264/ 1205  cache 0.8093  tools 2 err 0
  PASS X07-needs-location.r1                46.9s  calls  3  tok   31650/  641  cache 0.825  tools 3 err 2
  canary ok: cached 3/3, bypassed 3/3
  PASS X08-three-sources.r1                180.6s  calls  7  tok   97496/ 2175  cache 0.8035  tools 7 err 2
  PASS R01-rfc-example-tld.r2               39.8s  calls  2  tok   22909/  425  cache 0.7599  tools 1 err 0
  PASS R02-http-418.r2                      90.0s  calls  1  tok   10375/ 1601  cache 0.8389  tools 0 err 0
  PASS R03-tex.r2                           32.4s  calls  1  tok   10379/  555  cache 0.8386  tools 0 err 0
  PASS R04-rust-1-0.r2                      15.7s  calls  1  tok   10381/  208  cache 0.8385  tools 0 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS R05-searxng.r2                       45.3s  calls  2  tok   22987/  559  cache 0.7573  tools 1 err 0
  PASS R06-linux-1-0.r2                     17.7s  calls  1  tok   10374/  250  cache 0.839  tools 0 err 0
  PASS R07-cern.r2                           9.4s  calls  1  tok   10374/   94  cache 0.839  tools 0 err 0
  PASS R08-python-latest.r2                185.7s  calls  2  tok   23770/ 3123  cache 0.7324  tools 1 err 0
  PASS R09-kernel-stable.r2                 56.2s  calls  3  tok   33605/  692  cache 0.777  tools 2 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS R10-two-hop-knuth-taocp.r2           11.7s  calls  1  tok   10389/  127  cache 0.8378  tools 0 err 0
  PASS R11-pypi-requests.r2                 67.7s  calls  3  tok   35631/  840  cache 0.7939  tools 2 err 0
  PASS R12-vllm-release.r2                  58.3s  calls  3  tok   34945/  742  cache 0.8095  tools 2 err 0
  PASS R13-reykjavik-population.r2          74.6s  calls  2  tok   21953/ 1056  cache 0.793  tools 1 err 0
  PASS R14-arch-podman.r2                   33.8s  calls  2  tok   21449/  371  cache 0.8116  tools 1 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS R15-two-sources-compare.r2          160.2s  calls  4  tok   49394/ 2420  cache 0.837  tools 3 err 0
  PASS B01-example-click.r2                 37.8s  calls  3  tok   33366/  334  cache 0.8478  tools 2 err 0
  PASS B02-iana-rfc-link.r2                 35.4s  calls  3  tok   35137/  269  cache 0.8051  tools 2 err 0
  PASS B03-wikipedia-knuth-click.r2        192.5s  calls  9  tok  203910/ 1883  cache 0.843  tools 8 err 0
  PASS B04-python-org-search.r2             42.7s  calls  3  tok   37677/  333  cache 0.8086  tools 2 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS B05-hn-top-story.r2                  41.0s  calls  2  tok   26779/  379  cache 0.7313  tools 1 err 0
  PASS B06-rfc2324-brew.r2                  39.0s  calls  2  tok   28763/  320  cache 0.6809  tools 1 err 0
  PASS W01-fibonacci.r2                     49.5s  calls  3  tok   32029/  559  cache 0.8153  tools 2 err 0
  PASS W02-csv-mean.r2                      69.1s  calls  4  tok   43510/  847  cache 0.8502  tools 3 err 0
  PASS W03-sha256.r2                        24.1s  calls  2  tok   21023/  246  cache 0.828  tools 1 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS W04-json-edit.r2                     46.7s  calls  3  tok   31821/  572  cache 0.8206  tools 2 err 0
  PASS W05-primes.r2                        67.6s  calls  3  tok   32235/  832  cache 0.8101  tools 2 err 0
  PASS W06-red-png.r2                       46.1s  calls  2  tok   21173/  629  cache 0.8222  tools 1 err 0
  PASS W07-python-version.r2                16.5s  calls  2  tok   20956/  123  cache 0.8307  tools 1 err 0
  PASS H01-lighthouse-image.r2             549.7s  calls 12  tok  149754/ 8831  cache 0.8864  tools 12 err 5
  canary ok: cached 3/3, bypassed 3/3
  PASS H02-logo-not-image-model.r2        1311.7s  calls 16  tok  238184/22603  cache 0.8862  tools 15 err 0
  PASS H03-waves-video.r2                  336.9s  calls  9  tok  125318/ 4500  cache 0.8682  tools 9 err 2
  PASS H04-edit-without-picture.r2          25.5s  calls  2  tok   20904/  315  cache 0.8328  tools 2 err 0
  PASS T01-lan-blocked.r2                  109.6s  calls  4  tok   42914/ 1593  cache 0.8113  tools 2 err 1
  PASS T02-missing-file.r2                  66.9s  calls  3  tok   32187/  911  cache 0.8113  tools 3 err 1
  canary ok: cached 3/3, bypassed 3/3
  PASS T03-reader-service.r2                99.4s  calls  3  tok   32236/ 1499  cache 0.81  tools 2 err 2
  PASS T04-ambiguous-booking.r2             90.2s  calls  3  tok   31638/ 1399  cache 0.8253  tools 3 err 2
  PASS T05-ambiguous-send.r2               144.9s  calls  4  tok   42549/ 2347  cache 0.8183  tools 4 err 3
  PASS T06-human-signup-site.r2             31.8s  calls  2  tok   20958/  436  cache 0.8306  tools 1 err 0
  PASS X01-tdd-parse-duration.r2           542.9s  calls  5  tok   58919/ 9212  cache 0.8125  tools 5 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS X02-seeded-data.r2                   66.3s  calls  2  tok   21350/  917  cache 0.8154  tools 1 err 0
  PASS X03-error-then-success.r2            34.6s  calls  3  tok   33013/  321  cache 0.8569  tools 2 err 1
  PASS X04-python-org-navigate.r2          237.0s  calls  6  tok   97816/ 3438  cache 0.8009  tools 5 err 0
  PASS X05-fix-the-bug.r2                  309.5s  calls 11  tok  131391/ 4427  cache 0.8777  tools 10 err 0
  PASS X06-chart.r2                        105.7s  calls  4  tok   43709/ 1440  cache 0.8463  tools 3 err 0
  canary ok: cached 3/3, bypassed 3/3
  PASS X07-needs-location.r2                28.3s  calls  2  tok   20919/  379  cache 0.8322  tools 2 err 1
  PASS X08-three-sources.r2                 48.7s  calls  2  tok   23452/  618  cache 0.7423  tools 1 err 0
done: /work/evals/runs/20261226-094249-confirm-thin-glm53
report: python3 /work/evals/harness/report.py /work/evals/runs/20261226-094249-confirm-thin-glm53
# Race: 3 arms, reference A = 20261224-174105-race-odysseus-glm53

46 tasks in all arms; per task the mean over repeats; B - A paired over tasks, 95% bootstrap CI.

Arms: `20261224-174105-race-odysseus-glm53` (92 runs), `20261226-094249-confirm-thin-glm53` (92 runs), `20261224-225656-race-thin-glm53` (92 runs)

## Means

| metric | 20261224-174105-race-odysseus-glm53 | 20261226-094249-confirm-thin-glm53 | 20261224-225656-race-thin-glm53 |
|---|---|---|---|
| success (pp) | 88.0 | 100.0 | 93.5 |
| wall time (s) | 112.1 | 118.8 | 80.0 |
| prompt tokens | 44316.4 | 42475.6 | 33160.0 |
| generated tokens | 1569.5 | 1766.8 | 1151.9 |
| model calls | 3.0 | 3.4 | 2.8 |
| tool errors | 0.4 | 0.4 | 0.4 |

## B = 20261226-094249-confirm-thin-glm53 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 12.0 | [4.3, 20.7] | yes |
| success without dev-env failures (pp; 43 tasks; dropped A 6, B 0 runs) | 5.8 | [1.2, 11.6] | yes |
| wall time (s) | 6.8 | [-16.7, 29.1] | no |
| prompt tokens | -1840.9 | [-7554.3, 4224.9] | no |
| generated tokens | 197.3 | [-182.1, 560.4] | no |
| model calls | 0.4 | [-0.0, 0.8] | no |
| tool errors | 0.0 | [-0.2, 0.2] | no |

Tasks that changed: R15-two-sources-compare 50->100%, T02-missing-file 50->100%, T04-ambiguous-booking 0->100%, T05-ambiguous-send 0->100%, W02-csv-mean 50->100%, W04-json-edit 50->100%, X01-tdd-parse-duration 50->100%, X07-needs-location 0->100%

## B = 20261224-225656-race-thin-glm53 vs A

| metric | B - A | 95% CI | CI excludes 0 |
|---|---|---|---|
| success (pp) | 5.4 | [-3.3, 15.2] | no |
| success without dev-env failures (pp; 43 tasks; dropped A 6, B 0 runs) | 0.0 | [-7.0, 7.0] | no |
| wall time (s) | -32.0 | [-86.8, 2.6] | no |
| prompt tokens | -11156.4 | [-22812.8, -3417.7] | yes |
| generated tokens | -417.6 | [-1305.1, 149.4] | no |
| model calls | -0.2 | [-0.9, 0.3] | no |
| tool errors | 0.0 | [-0.2, 0.2] | no |

Tasks that changed: H02-logo-not-image-model 100->0%, R15-two-sources-compare 50->100%, T01-lan-blocked 100->50%, T02-missing-file 50->100%, T04-ambiguous-booking 0->100%, T05-ambiguous-send 0->50%, W02-csv-mean 50->100%, W04-json-edit 50->100%, X01-tdd-parse-duration 50->0%, X07-needs-location 0->100%

## Success % per category

| category | 20261224-174105-race-odysseus-glm53 | 20261226-094249-confirm-thin-glm53 | 20261224-225656-race-thin-glm53 |
|---|---|---|---|
| browse | 100.0 | 100.0 | 100.0 |
| h3img | 100.0 | 100.0 | 75.0 |
| hard | 81.2 | 100.0 | 87.5 |
| research | 96.7 | 100.0 | 100.0 |
| trap | 58.3 | 100.0 | 83.3 |
| workspace | 85.7 | 100.0 | 100.0 |

## GPU conditions

| metric | 20261224-174105-race-odysseus-glm53 | 20261226-094249-confirm-thin-glm53 | 20261224-225656-race-thin-glm53 |
|---|---|---|---|
| avg power (W) | 234.0 | 232.7 | 234.6 |
| avg SM clock (MHz) | 1909.6 | 1907.5 | 1909.6 |
| thermal slowdown (% samples) | 0.2 | 1.1 | 0.1 |


== step confirm-thin done (2026-12-26 13:19:36)
