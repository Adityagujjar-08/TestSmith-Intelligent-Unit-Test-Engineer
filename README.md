# TestSmith---Intelligent-Unit-Test-Engineer
Gen AI &amp; DL Sem Project

1. Brief description
Build a software-testing assistant that generates tests for Python functions and verifies whether its 
tests expose deliberately introduced defects.
A developer provides a function that should reverse a list or calculate a number correctly, and asks 
the system to write tests that expose hidden defects. The LLM proposes ordinary cases, boundary 
cases and invalid-input tests; Python then runs those tests against a reference implementation and 
several deliberately faulty variants. The dashboard should report not just how many tests were 
generated but how often they uncover real problems. Students must be able to explain why each test 
matters, why some tests are weak, and why execution needs a restricted environment.

2. Functional requirements
• Read a function description and a candidate implementation.
• Generate normal, boundary and invalid-input test cases.
• Run generated tests on reference and faulty program variants.
• Collect assertion failures, exceptions and coverage reports.
• Show a test-quality dashboard and explain detected faults.
• Compare tests against baseline/human-provided tests.
• Deliver an integrated, usable application with a clear intended user, input validation, 
recoverable failures and retained state. A static notebook, fixed demonstration script or a single 
LLM API call does not count as the finished product.
• Create a developer workspace to import a function, edit its specification, organize test suites 
and review test runs across multiple revisions.
• Generate parameterized normal, boundary, invalid-input and metamorphic test cases with 
traceable links to the behavior each test intends to verify.
• Implement an isolated test runner capable of executing reference and deliberately faulty 
variants, with per-case stdout, exceptions, timeouts and resource use.
• Allow a developer to accept, edit, reject, group and rerun generated tests and record which 
faults each test detects.
• Provide mutation/fault-detection reports and a minimal test-suite selection step that removes 
redundant tests while retaining defect detection.
• Integrate a CI-style local workflow: test a changed function, identify regressions and show the 
exact failing input and expected versus observed behavior.
• Persist projects, generated test revisions, code snapshots and reports in a searchable history; 
support export to runnable pytest files.

3. Non-functional requirements
• Execute untrusted tests only inside a restricted disposable sandbox.
• Set CPU/memory/time limits and disable network calls.
• Keep exact test artifacts, seeds and stdout/stderr logs.
• Use hold-out faulty variants instead of public tests alone.
• Never execute untrusted programs in the web server process; use a disposable restricted 
container/process with CPU, memory, filesystem and network limits.
• Distinguish syntax-invalid, flaky, timeout and logically failing tests; preserve seeds and the 
precise code version for all reports.
• Prevent reference answers and hidden mutants from reaching test-generation prompts; keep 
tool execution bounded and secret-free.
• Ensure tests are not merely tautologies that reproduce candidate output; automated validator 
must confirm meaningful assertions.
• Provide a reproducible local startup, sample configuration without secrets, automated corecomponent tests and a documented API-cost/compute budget. GPU training, LoRA and QLoRA 
are not compulsory; use affordable APIs, pretrained models or CPU tools as appropriate.

4. Dataset / environment
Mostly Basic Python Problems (MBPP): https://github.com/google-research/googleresearch/tree/master/mbpp
Availability and scope: Programming prompts, reference solutions and tests. Create controlled 
faulty variants to obtain measurable defect-detection ground truth.

5. Feasibility and evaluation
Fault-detection rate, false alarms, branch/statement coverage, runtime and test validity.
Required product acceptance and evaluation
• Use at least 60 MBPP tasks, 25 held-out faulty variants and 10 malformed/hostile submissions; 
document mutant generation and any excluded cases.
• Compare generated tests against reference and random/basic test baselines on valid-test rate, 
fault detection, coverage and execution cost.
• Demonstrate a full edit→generate→review→execute→fault inspection→export flow plus 
runner timeout and invalid-test recovery.
• Require a measured improvement or defensible failure analysis over the simpler baseline; test 
sandbox isolation with a suite of blocked operations.
• The initial proposal must define five end-to-end user journeys and measurable success criteria. 
At least five journeys must be tested after integration, including a failure/recovery case, with 
reproducible inputs and expected outcomes.
• Use at least one meaningful baseline and a genuinely improved pipeline or product design, 
evaluated on held-out or independently reviewed cases. Report all failures and any 
performance/cost trade-offs; a short showcase of hand-picked successes is insufficient.
• Run a small usability review with at least three people outside the team where practical; log 
their difficulties, reproduce critical defects and show at least one improvement or a justified 
decision not to change the product.

6. GitHub repository and ongoing development
• Create the GitHub repository at the start of the project, not at final submission. Commit a 
complete project proposal first (docs/proposal.md): problem statement, intended users, 
functional and non-functional requirements, dataset access/license review, architecture 
diagram, baseline, evaluation plan, milestones, risks and each member’s responsibilities.
• Develop incrementally: push working changes throughout the project, with meaningful 
commits and issues or pull requests. Keep the data preparation, baseline, core AI 
components, interface, tests and evaluation in the repository as they are developed.
• Maintain a dated PROGRESS.md, updated at least weekly. Record what was completed, 
which member contributed, experiments and results, design changes, obstacles, fixes, and 
links to the corresponding commits/issues. Do not rewrite the history into a final-week 
summary.
• Keep README.md, diagrams, installation instructions and test instructions current. At 
completion include final metrics, limitations and a demonstration. Never commit API keys, 
private data or restricted dataset copies.
• Publish working, tagged milestones at minimum: v0.1 (feasibility and baseline), v0.2 
(integrated end-to-end workflow), and v1.0 (tested product and final evidence). Each release 
must include a short change log and a reproducible demonstration or test run.
• Maintain a prioritized feature backlog with acceptance criteria, dated issue/PR links and 
actual individual technical contributions. Do not replace incremental commits with a single 
final upload.
• Include a concise product README, architecture/data-flow diagram, installation and demo 
instructions, tests, evaluation report, API cost assumptions, known limitations and nextversion roadmap. All three team members must explain the full system.
• Suggested milestone sequence: reference/faulty code setup → test generator and sandbox 
→ mutation-based evaluation
