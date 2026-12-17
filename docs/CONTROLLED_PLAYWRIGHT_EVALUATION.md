# Controlled Playwright evaluation v1

Eight independently injected faults and one evidence-withheld variant measure AFRA on a small, authored Chromium cohort. All HTML, actions and network responses originate in the AFRA harness. The unit of evaluation is a failed attempt. P04 and P09 share an underlying trial.

## Dataset and ground truth

Each case gets a fresh offline browser context for its healthy control and another for the fault. Both use a four-second action/assertion timeout. Only fixed local route responses are available. Capture requires the control to succeed and the injected action to fail. Separate DOM queries, page state or request events record the witnesses below. The verifier checks those observations and the captured error against the versioned labels.

| ID | Intervention | Independent control → fault observation | Gold symptom set | Supported diagnostic family |
|---|---|---|---|---|
| P01 | Change matching button ID | Match count 1 → 0 | Timeout, locator resolution | Unknown |
| P02 | Hide matching button | Visible true → false | Timeout, locator resolution/actionability | Actionability |
| P03 | Duplicate matching button | Match count 1 → 2 | Strict mode | Locator ambiguity |
| P04 | Change text with expectation fixed | Rendered Go → Wait | Assertion, timeout | Unknown |
| P05 | Refuse main document | Body ready → request-failed event | Navigation, network | Network dependency |
| P06 | Close page before click | Closed false → true | Execution interruption | Browser environment |
| P07 | Refuse fetch subresource | Fetch returns ready → request-failed event | Network | Network dependency |
| P08 | Disable matching button | Enabled true → false | Timeout, locator resolution/actionability | Actionability |
| P09 | Withhold error from P04 | Same P04 witness, failed status retained | Insufficient evidence | Unknown |

The paired intervention establishes the cause **inside the fixture**. A timeout waiting for a locator cannot distinguish a renamed control from delayed rendering. A text mismatch cannot identify whether the app or the expectation is wrong. Those cases require abstention on the causal family. A supported family elsewhere is still provisional. The oracle records both the confirmed fixture cause and what the report alone supports.

In `evaluation/controlled_v1/`, `capture.py` generates the fixtures. `fixtures/reports.json` contains actual Playwright Python error messages in minimal Playwright JSON reporter envelopes, with generic test, file and suite names. `versions.json` records the browser and binding. `witnesses.json` and `oracle.py` are scoring inputs. Each oracle entry includes the intervention, cause, expected symptoms, target, citation fields, label status and sufficiency. Witnesses are independent observations from the same harness, without independent human adjudication.

`diagnose.py` takes only blinded reports or normalized failure inputs. It runs the intake parser, redactor, normalizer, evidence extractor, classifier and existing workflow. Each arm receives the same normalized evidence digest per case. Stable IDs identify evidence without carrying a scenario name. History is empty for every case. The provider sees the existing bounded provider contract. No oracle, control outcome, intervention, fixture path or human diagnosis is supplied. Actual error text can of course reveal the observed failure. The scorer compares predictions against labels separately.

## Measured results

One sequential replay of the nine frozen attempts, Playwright 1.64.1 and Chromium 156.0.8078.4. Fractions below are counts. A dash means the arm did not produce that kind of output.

| Metric and denominator | Classifier only | Mock workflow |
|---|---:|---:|
| Exact gold symptom set / attempts | 7/9 | 7/9 |
| Top diagnostic family equals gold, including unknown / attempts | — | 6/9 |
| Gold-aligned citations / all emitted citation occurrences | 12/14 | 5/8 |
| Unsupported hypotheses / all emitted hypotheses | — | 11/16 |
| Spurious symptom labels / gold-negative case–label pairs | 2/67 | 2/67 |
| Explicit top unknown / cases with insufficient causal evidence | — | 1/3 |
| Completed arm / attempts | 9/9 | 9/9 |
| Rejected or unavailable provider diagnoses / attempted provider diagnoses | — | 0/9 |
| Mean elapsed milliseconds per attempt, one run | 0.55 | 10.38 |
| External API calls / reported token usage | 0 / unavailable | 0 / unavailable |

The provider arm reuses the classifier's symptoms. Its top family is the highest-ranked validated hypothesis. A provider failure counts as a missed target and cannot earn abstention credit. The classifier produces symptom findings only. Its explicit insufficient-evidence finding on the withheld-error case occurred in 1/1 such case.

Citation precision requires the cited ID to resolve to a gold evidence field in that attempt **and** the cited claim's category to match the gold annotation. V1 annotates the observed primary error as positive evidence, with no gold contradicting fields. Each occurrence counts once, including repeated IDs across different claims. The classifier is scored on finding citations and providers on hypothesis citations. The metric measures field- and category-level support. It cannot establish sentence-level entailment. Unsupported means the hypothesis was marked unsupported or lacks any gold-aligned support, including speculative alternatives. The false-positive denominator uses all nine Task 011 symptom labels, excluding each case's gold positives.

Classifier completion requires findings. Workflow completion requires all seven existing investigation stages to complete, including explicitly approved stored-evidence recipes in this offline evaluation. Wall time covers diagnostic processing and recipe/report stages where applicable, excluding capture, intake and scoring. Provider usage sums reported input/output tokens separately and gives the number of reporting cases. Missing usage stays unknown.

P03 adds a spurious locator symptom from the generic wait log. P04 misses the assertion and adds the same locator symptom. The mock proposes synchronization for P01 and P04 and abstains on P07 despite the fetch failure. These are observed benchmark errors and useful regression targets. Gemini was not run. No account-specific free quota was verified.

## Reproduce from the repository root

Offline replay needs the existing development and API dependencies. Browser regeneration additionally needs the Playwright browser extra and its matching locally installed Chromium. For exact version reproduction, use the versions in the frozen metadata.

```powershell
.\.venv\Scripts\python.exe -m evaluation.controlled_v1.benchmark
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_controlled_evaluation.py
.\.venv\Scripts\python.exe -m evaluation.controlled_v1.capture .afra_task012_fresh
.\.venv\Scripts\python.exe -m evaluation.controlled_v1.benchmark --capture .afra_task012_fresh
```

Choose a new destination per capture. Two separate generations on the verified system produced byte-identical reports, witnesses and versions. Replays returned identical per-case predictions, evidence digests and scores after excluding latency. Browser versions, retry counts and machine load can change message details or timings on other systems.

The optional `--confirm-free-gemini` flag adds the existing Gemini adapter only with explicit Gemini configuration and the checksum-pinned frozen cohort. Use it only after independently verifying an unbilled free-only project and available quota. It attempts one diagnosis per case. The harness cannot verify billing eligibility. Offline evaluation needs no key or network access.

This cohort covers one browser engine, one binding, fixed English errors and one synthetic document. It excludes customer data, historical retrieval, live application bugs and real test execution by investigation recipes. Results measure controlled diagnostic behavior. They cannot estimate field accuracy or provider superiority.
