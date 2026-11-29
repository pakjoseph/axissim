# M9.0 Shared-Memory QoS Closure

**Disposition:** NO-GO for M9 memory-QoS implementation or candidate study.
**Accepted baseline:** `main@6006f7bea8a8f8e24b8ff2f7f98765aba738c901`.

M9.0 found no workload-backed, action-changing question that justifies adding a memory arbiter. This closes the design gate; it does not reject future memory-QoS research if the missing evidence becomes available.

## Existing scheduling boundary

AxisSim's discrete-event model schedules non-preemptive tasks on one DMA, one RVV, and one NPU resource. Camera, preprocessing, NPU-operand, postprocessing, and profiled-operator transfers use the single `DMA+DRAM` resource. The task's modeled service duration is `dma_setup_us + bytes / dram_bandwidth_gbps / 1000`. FCFS, fixed-priority, and EDF arbitrate ready tasks; they do not arbitrate memory requests within a client queue.

Profiled workloads provide operator dependencies and aggregate logical activation/weight bytes. The simulator derives transfer-task readiness from those dependencies. Traces identify task/work-unit, resource, and task interval; they do not identify per-client request IDs, request sizes, or request arrivals. `rvv_memory_accounting=extra_traffic` changes the byte/energy ledger without scheduling a second transfer.

## Why a new QoS policy is not warranted

The existing inputs do not establish two independently evidenced memory clients, their request streams, and their service objectives. The QoS-named CSVs describe frame arrivals. The 30 fps deadline is a configured workload assumption, not a sourced per-client service agreement. The optional `control_ops` task is RVV work with no DMA bytes. The accepted project decision against converting RT-Bench, TACLeBench, or PapaBench demand into AxisSim RVV operation units remains in force; the prior source-review artifact was not recovered in this gate.

M5 already selects FCFS, fixed-priority, and EDF in its task-scheduler design-space study. MNIST and M5 already vary declared bandwidth against model-derived traffic. These support conclusions about the existing task and serial-transfer abstractions. Repeating them would not establish cross-client memory QoS. A synthetic request queue could check mechanics, but would not support a representative performance conclusion or an architecture choice.

## Reconsider M9 only with new evidence

Before another design gate, identify a concrete architecture decision and its resource boundary: task arbitration on a DMA engine, shared bandwidth among requesters, or DRAM-controller arbitration. For at least two clients, provide a pinned workload or explicitly owner-approved model with request source/type/size, release and dependency semantics, resource ownership, and the provenance of priorities or deadlines.

A later comparison would need the same clients, requests, service capacity, initial state, completion requirements, and finite/sustained measurement interval across policies. Independent small-case tests should check eligibility, request and byte conservation, queue limits, deterministic ties, completion attribution, and retained unfinished demand. These tests would verify model mechanics, not physical memory behavior.

No DRAM commands, physical transfer latency, power, energy, real-time guarantee, or hardware QoS conclusion follows from the current model. M9.1 and a new memory arbiter remain unauthorized. The accepted M5 archive storage-risk waiver and the M7.2b/M7.3/M8 decisions remain unchanged.

## Evidence record

The detailed private M9.0 design report and fresh-context EGM review remain separate under `.codex/egm-artifacts/axissim/m9.0_research_design_gate/`. Their SHA-256 identities at closure are:

- Research gate report: `d8180cc51431d86f76d16ae5ba40c14fed11c5f44cfa52159717db9e60396759`
- EGM review record: `f31353bbbe4603fad12ec4e0197f048182d017b867d7a3d5417704f768fe41b2`

Those private files are not public documentation dependencies. This tracked closure preserves the decision, its source-grounded rationale, and the conditions for reconsideration.
