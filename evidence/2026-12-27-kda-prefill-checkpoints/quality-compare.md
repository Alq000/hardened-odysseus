# Paired comparison: B = 20261227-061914-oq-kdackpt-glm53  vs  A = 20261227-055559-oq-cc-frac70-glm53

12 tasks in both; per task the mean over repeats, then B - A; 95% bootstrap CI over tasks.

| metric | A | B | B - A | 95% CI |
|---|---|---|---|---|
| success (pp) | 87.5 | 87.5 | 0.0 | [-12.5, 12.5] |
| success without dev-env failures (pp) | 95.5 | 95.5 | 0.0 | [-13.6, 13.6] |
| wall time (s) | 35.6 | 30.9 | -4.6 | [-10.5, 1.3] |
| prompt tokens | 39876.3 | 37556.7 | -2319.7 | [-8266.0, 2439.2] |
| generated tokens | 272.7 | 283.3 | 10.6 | [-45.0, 77.0] |
| model calls | 2.7 | 2.5 | -0.2 | [-0.5, 0.0] |
| tool errors | 0.3 | 0.2 | -0.0 | [-0.3, 0.2] |

Dev-env failures (auth-off approval bug, not the model): A 2 runs, B 2 runs; the second row leaves them out (11 tasks).

| GPU conditions | A | B |
|---|---|---|
| avg power (W) | 230.8 | 242.1 |
| avg SM clock (MHz) | 1901.9 | 1890.5 |
| thermal slowdown (% samples) | 5.5 | 8.9 |
| power cap (% samples) | 26.1 | 32.4 |

Tasks that changed:

- W05-primes: 100% -> 50%
- X04-python-org-navigate: 50% -> 100%
