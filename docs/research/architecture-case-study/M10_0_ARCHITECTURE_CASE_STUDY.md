# AxisSim Architecture Case Study

Prepared from accepted AxisSim baseline `8044efa93e17b89ea1679c191e1733ae8f1b3c5c`. The report reuses saved research artifacts and creates no new simulator results.

## Executive overview

This case study uses two accepted AxisSim studies to show how workload mapping, abstract compute capacity, logical data movement, and persistent weight reuse affect modeled results. The studies answer different questions and use different contracts. Their numbers are not combined into one architecture ranking.

The first study is a shape-only signed-i16 GEMM accounting experiment. It compares an RVV row mapping with a generic tiled-matrix mapping and varies abstract MAC capacity, declared serialized backing-store bandwidth, and setup cycles. Its outputs are analytical cycles and logical payload bytes.

The second study uses the existing profiled MNIST-12 workload for a finite 30-frame weight-residency comparison. It reports modeled logical traffic, configured-coefficient energy accounting, and a break-even budget for all missing incremental residency costs. It does not measure SRAM energy.

The supported conclusion is methodological: explicit mapping and reuse assumptions can materially change the outputs of a model, and the resulting tradeoffs can be stated quantitatively. None of the reported cycles or latency values is measured hardware latency. The evidence does not validate AxisSim against physical silicon, establish an RVV-versus-matrix winner, or establish an energy advantage for resident weights.

## Architecture and simulation scope

AxisSim is a C++ discrete-event simulator with separate analytical mapping contracts. The two examples here exercise different parts of that system:

| Study | Workload and contract | Quantity under investigation |
|---|---|---|
| M6.3d | Three small, shape-only GEMMs; signed 16-bit inputs, signed 32-bit accumulation with explicit modulo-2³² behavior; no actual tensor values | Mapping-derived logical bytes and compute/serialized-cycle estimates |
| M8.0 | Existing MNIST-12 profiled graph; 30 periodic frames with a 33,333 µs period and relative deadline | Weight residency's modeled traffic and energy-accounting break-even threshold |

M6.3d and M8.0 are not a paired experiment. They use different workloads, result contracts, and accounting boundaries. A cycle from the GEMM shape calculator must not be compared to an MNIST frame latency or energy value.

## Research method and evidence handling

The original C++ study outputs remain the authority for modeled work, traffic, and cycles. This report's derived-data file extracts saved result fields; it does not reimplement either simulator model. The M8.0 check independently reconciles byte and coefficient arithmetic against its saved results.

This case-study package includes a byte-preserving copy of the accepted M6.3d review-stage bundle under `evidence/m6.3d-final/`. A checkout containing this directory can run the existing M6.3d verifier and inspect all 24 request/result pairs, the manifest and plan, ledgers, provenance, summaries, reports, and accepted SVGs. This copy is a reproduction snapshot; the original study output remains owner-local and is not reclassified as a checked-in historical reference. The copied bundle passes the existing verifier. Its canonical artifact manifest has SHA-256 `d46b861e7efaa3a8cc52e0893e7b4015c3eb1621bc99bef2a4db67ef9e091c77`; its study run ID is `ea77f5bfbed46a146eb34af15e911626afc6294171c22e4b1470def86d789a81`. The study runner revision is `71de48486734de77660e6c24c03fe1868306f6a6`, and its source SHA-256 is recorded in the bundle. The manifest input SHA-256 is `478a6dffabb6a950211280aff5df03543e50425187e3aba44b4e020a4c56dde7`. The C++ executable SHA-256 is `ce13b75a5a4884be18d618fca3a920a905ade99fed7c2cc18f717a8fadd31dc1`. The C++ source revision, compiler identity/version, and build configuration were recorded as unknown; they remain unknown here.

M8.0's original result bundle is already tracked at `experiments/weight_residency_break_even/results/m8.0-3c76beb/`. Its SHA-256 manifest is verified by the reproducibility tool. The study records source revision `3c76beb8c3665f9dd3efec9765fb8e1e581374a8`, executable SHA-256 `c203d4fc9c2d7d905f4e02ae2dd2809ceb6f7c504ceca99e971532721a3d8d54`, AppleClang `21.0.0.21000401`, CMake `4.4.5`, C++20, and Darwin ARM64. These are identities recorded with that historical run, not a claim that every build input was source-reproducible.

The M6.3d accepted SVG below is served directly from the hash-verified study bundle. The two M8.0 figures are generated from the checked-in study JSON and manifest by `tools/build_architecture_case_study.py`. `derived-artifact-manifest.json` records the source bundle identities and hashes for generated files.

The derived manifest also records a SHA-256 and size for each of the other 67 files in this case-study directory, including this report and the M6.3d snapshot. Its own SHA-256 is reported separately during final acceptance and PR verification.

## Case study A — GEMM mapping and backing-store sensitivity

### Workload and mapping assumptions

M6.3d reused the accepted M6.3c set of three mathematical work units:

| Shape | M × N × K | Matrix tile M × N × K | Matrix local capacity | Useful MACs |
|---|---:|---:|---:|---:|
| Tiny | 2 × 2 × 3 | 2 × 2 × 2 | 32 B | 12 |
| Aligned | 4 × 4 × 4 | 2 × 2 × 2 | 32 B | 64 |
| Partial | 3 × 5 × 2 | 2 × 3 × 2 | 44 B | 30 |

The capacity column is the generic tiled-matrix arm's declared local working-set constraint; this mapping contract does not apply that capacity check to the RVV arm.

The workload counts one useful MAC per multiply-accumulate and two conventional arithmetic operations per MAC. The RVV arm uses the row-oriented mapping, with 4 or 8 vector lanes, VLEN 128 or 256 bits, SEW 16, LMUL 1, and one MAC per lane-cycle. The generic tiled-matrix arm uses an output-stationary tile mapping with 4 or 8 abstract MAC slots per cycle. These P4/P8 settings normalize only the named abstract compute-capacity input. They do not imply equal silicon area, power, storage, or implementation cost between RVV and matrix hardware.

The study varies exactly four declared serialized-service settings: 1,000,000,000 or 64,000,000,000 decimal bytes/second, each with either zero or one setup cycle per transfer batch. C++ computes A/B read service, compute cycles, C write service, and their serialized total. Reads use the evaluator's aggregated A+B read term; writes use a separate C term. No compute/transfer overlap is modeled.

### Results at 1 GB/s and zero setup

The table reports logical payload bytes per work unit, compute-only cycles, and the C++ serialized total in cycles per work unit. The serialized total includes modeled read service, compute, and write service under the stated sensitivity input.

| Shape | Compute capacity | RVV bytes; compute / serial cycles | Matrix bytes; compute / serial cycles |
|---|---:|---:|---:|
| Tiny | P4 | 52 B; 6 / 58 | 40 B; 3 / 43 |
| Tiny | P8 | 52 B; 6 / 58 | 40 B; 3 / 43 |
| Aligned | P4 | 224 B; 16 / 240 | 192 B; 16 / 208 |
| Aligned | P8 | 224 B; 16 / 240 | 192 B; 16 / 208 |
| Partial | P4 | 132 B; 12 / 144 | 124 B; 10 / 134 |
| Partial | P8 | 132 B; 6 / 138 | 124 B; 8 / 132 |

The accepted serialized-cycle breakdown plot separates the returned read, compute, and write components across the study's shape, capacity, bandwidth, and setup cases. It is a plot of analytical model outputs, not a time trace.

![Accepted M6.3d serialized cycle component breakdown](evidence/m6.3d-final/plots/serialized-cycle-breakdown.svg)

### What changes with the declared assumptions

For the partial P8 case, the RVV mapping has fewer compute-only cycles (6 versus 8), while the serialized total changes with the declared service input:

| Declared bandwidth | Setup | RVV compute | Matrix compute | RVV read + compute + write | Matrix read + compute + write |
|---:|---:|---:|---:|---:|---:|
| 1 GB/s | 0 cycles/batch | 6 | 8 | 72 + 6 + 60 = 138 | 64 + 8 + 60 = 132 |
| 64 GB/s | 0 cycles/batch | 6 | 8 | 2 + 6 + 1 = 9 | 1 + 8 + 1 = 10 |
| 1 GB/s | 1 cycle/batch | 6 | 8 | 84 + 6 + 63 = 153 | 72 + 8 + 64 = 144 |
| 64 GB/s | 1 cycle/batch | 6 | 8 | 14 + 6 + 4 = 24 | 9 + 8 + 5 = 22 |

These are four outputs for the same partial P8 workload and mapping assumptions; only the declared backing-store sensitivity inputs vary. Under the low-bandwidth settings, the matrix arm has lower serialized totals in this case despite its higher compute estimate. At the high-bandwidth, zero-setup setting, the RVV arm's total is lower. This is a sensitivity of the specified serial equation, not a measured ranking or proof of a memory bottleneck. A positive setup term can remain when bandwidth is high, and ceiling-rounded transfer cycles need not vanish.

P4-to-P8 reduced compute and serialized totals only for the partial shape: the RVV estimate changed from 12 to 6 compute cycles and 144 to 138 serial cycles at 1 GB/s with zero setup; matrix changed from 10 to 8 and 134 to 132. Tiny and aligned estimates did not change with P4/P8 in this model. The partial shape also uses a different matrix tile geometry from the other two shapes, so cross-shape differences cannot be attributed to shape alone.

The saved study reports all five preregistered H1–H5 criteria as met over the complete 24-request matrix. Here “met” means the deterministic condition occurred in the returned model fields. It is not empirical validation.

| Check | Accepted result |
|---|---|
| H1 — mapping traffic/service difference | 22 of 24 pairs had differing logical payload/batch behavior and differing returned read-plus-write service cycles. |
| H2 — P4 to P8 | Both compute-only and serialized totals fell in 8 of 24 matched comparisons; all eight were partial-shape comparisons. |
| H3 — bandwidth monotonicity | In all 24 matched comparisons, moving from 1 to 64 GB/s did not increase service or totals; read, write, and total estimates each decreased in all 24. |
| H4 — setup attribution | One setup cycle per batch increased totals in all 24 matched comparisons with nonzero transfer batches; increases ranged from 5 to 36 cycles. |
| H5 — compute/serial ordering differs | Three of 24 cases had different strict compute and serialized-total orderings. |

These outcomes demonstrate properties of the C++ equation under its chosen inputs; they do not establish physical bandwidth behavior.

### Interpretation limits

This is a shape-level operation and mapping comparison, not functional GEMM execution on real matrix operands. Logical A/B/C payload bytes are not physical memory transactions. The serialized sensitivity has no queues, arbitration, caching, residency, command-level DRAM behavior, or overlap. P4/P8 does not provide a fair physical cost normalization between RVV and matrix designs. The results therefore do not support a hardware winner, speedup, physical bottleneck, power, energy, area, proprietary-engine compliance, or silicon-performance claim.

## Case study B — MNIST-12 weight residency break-even

### Controlled comparison

M8.0 compared the same profiled MNIST-12 graph and architecture configuration with two mapping plans: no persistent weight residency and persistent residency for two operators. The run used 30 frames, a 33,333 µs period and deadline, 16,384 B declared weight-store capacity, and 13,600 B of resident weights. The 8,192 B negative control was rejected because it could not hold the declared resident set.

Key fixed configuration values recorded in the run provenance were a 1,024-MAC NPU at 1 GHz with a 64 × 64 × 128 tile; an 8-lane, 256-bit RVV at 1 GHz; 20 GB/s declared DRAM bandwidth; enabled DMA double buffering with 3 µs setup; and 131,072 B general SRAM capacity. Energy accounting used 15 pJ per logical DRAM byte, 1.5 pJ per the same logical transfer byte for DMA, 0.20 pJ per NPU MAC, and 0.40 pJ per vector operation. These are configured model coefficients, not measured hardware parameters. All static power overrides in this scenario were set to zero; this is not evidence of zero physical static power.

The provenance sidecars state that exact input bytes were captured and used. Both arms share the same root configuration (`mnist12_profiled.conf`, SHA-256 `1cef33ad9857ae82c0b16bf3e1d85a67355b7a785040cccc746bf4099f29e712`), included architecture, implementation and energy configurations, and MNIST-12 profile (SHA-256 `5eb88f191b418855274c699c88230e358a61f3cdcec1686bbf18d1c9cbc1eea1`). The no-residency mapping plan hash is `298b2676e7067b3a1032994569581a4d347551171d9ceba3e5e701dfd91e24af`; the persistent-weight plan hash is `0aa99d4c0373c2128579b207ac5d1582de7726026b02a6624b3c90b3bc9bea2c`. All configuration-file hashes are retained in the generated `case-study-data.json`.

### Traffic and finite-run outcomes

Both arms report 290,176 B in the first-frame ledger. The no-residency steady-state per-unit ledger remains 290,176 B; the resident mapping reports 276,576 B, a 13,600 B difference. This is an aggregate C++ accounting field and not an individual frame's physical transfer trace. Over the finite 30-frame run, total logical DRAM payload falls from 8,705,280 B to 8,310,880 B, a 394,400 B reduction. The arithmetic is 13,600 B × 29 later frames; initial loading remains in the first frame.

![M8.0 first-frame and steady-state logical traffic](figures/weight-residency-traffic.svg)

The paired run completed 30/30 frames in both arms. Makespan changed from 966,713.506800 µs to 966,712.826800 µs; mean frame latency from 56.419533 µs to 55.762200 µs; and P99 frame latency from 56.506800 µs to 56.200260 µs. Deadline misses remained 0/30 in both arms. These P99 and deadline results describe only this finite 30-frame model run.

### Break-even accounting

At the base coefficients, the modeled DRAM term saved is 394,400 B × 15 pJ/B = 5,916,000 pJ (5.9160 µJ). The DMA energy term is 394,400 B × 1.5 pJ/B = 591,600 pJ (0.5916 µJ). They sum to 6,507,600 pJ, or 6.5076 µJ, for the 30-frame observation. Dividing by 30 completed frames gives an arithmetic average budget of 0.21692 µJ per completed frame.

DRAM and DMA energy apply separate coefficients to the same logical transfer-byte counter. These are additive model-accounting terms, not independent measurements of DRAM and DMA traffic. The 6.5076 µJ value is the maximum budget for all additional unpriced residency-related costs before the modeled energy difference is erased. It is not an SRAM energy estimate, an access-level allowance, or evidence that actual SRAM cost is below the threshold. The simulator does not provide the SRAM action counts and characterized costs needed to make that determination.

| Coefficient sensitivity | DRAM coefficient | DMA coefficient | Total additional unpriced SRAM-energy budget over 30 frames |
|---|---:|---:|---:|
| Base | 15 pJ/B | 1.5 pJ/B | 6.5076 µJ |
| DRAM coefficient 0.5× | 7.5 pJ/B | 1.5 pJ/B | 3.5496 µJ |
| DRAM coefficient 2× | 30 pJ/B | 1.5 pJ/B | 12.4236 µJ |
| DMA coefficient 0.5× | 15 pJ/B | 0.75 pJ/B | 6.2118 µJ |
| DMA coefficient 2× | 15 pJ/B | 3 pJ/B | 7.0992 µJ |

![M8.0 coefficient sensitivity for the incremental unpriced SRAM-energy budget](figures/sram-break-even-budget.svg)

The coefficient multipliers are arithmetic sensitivity cases. They are not statistical uncertainty bounds or characterization ranges. A positive modeled threshold is a useful decision boundary for future SRAM evidence, but M8.0 alone cannot determine on which side of it a physical implementation would fall.

## Cross-study engineering lessons

1. **Separate work, movement, and service assumptions.** M6.3d shows that an analytical compute estimate and a serialized total can order the same mappings differently when declared service inputs change.
2. **State the accounting boundary.** M8.0 distinguishes initial weight loading from subsequent reuse in aggregate traffic accounting and puts a total-run break-even budget on the energy terms it does model.
3. **A threshold is not a measurement.** M8.0 quantifies how much additional unpriced energy could be tolerated under its configured coefficients. Missing SRAM action and cost data prevent an energy verdict.
4. **Model validation is layered.** These studies provide deterministic contract and accounting checks. They do not constitute physical hardware validation.

The accepted M7 work remains bounded: M7.1's matrix command/state model and M7.2a synthetic accounting are accepted components, but matrix execution is not integrated into a functional production workload graph. M7.2b architecture screening remains NO-GO/deferred; M7.3a remains REJECTED and M7.3b DEFERRED. M8.1 is not authorized. M9.0 closed NO-GO because provenance-backed competing per-client memory request streams and service objectives are absent. No result in this case study reopens those decisions.

## Reproduction instructions

From the repository root, verify the exact saved inputs and derived case-study assets:

```sh
python3 experiments/run_matrix_mapping_study.py verify \
  --bundle docs/research/architecture-case-study/evidence/m6.3d-final
python3 tools/build_architecture_case_study.py --check
python3 tests/architecture_case_study_tests.py
```

The `--check` command validates the M6.3d and M8.0 input bundles, recomputes expected derived JSON/SVG/manifest bytes in memory, compares them to the files on disk without rewriting, and verifies the complete case-study file inventory against the recorded package hashes.

To regenerate the case-study data JSON, the two M8.0 SVGs, and their derived artifact manifest from the unchanged bundles:

```sh
python3 tools/build_architecture_case_study.py --write
python3 tools/build_architecture_case_study.py --check
```

These commands verify saved evidence and regenerate derived presentation artifacts; they do not run the simulator or repeat either experiment. Python 3.10+ and its standard library are sufficient. The M6.3d figures are the original verified SVG artifacts; their plot data are in the same bundle. The M8.0 figures are deterministically generated by the tool above. M6.3d's recorded compiler and C++ source identities remain unknown, as reported in its provenance.

The original M8.0 result JSON, trace CSVs, per-run provenance, manifest, and summary are retained in the checked-in result bundle. M8.0 same-binary repeat identities are recorded in study.json. The M5 archive's local identity and inventory had been verified previously, but the full historical bundle was not replayed for this case study. Independent off-device restoration remains unverified under the existing approved local-storage risk waiver.

## Technical conclusions

The accepted evidence supports two bounded findings. First, under M6.3d's explicit assumptions, mapping-derived logical payload and serialized service can change the relationship between compute-only and combined analytical cycle estimates. Second, under M8.0's configured accounting coefficients, persistent weight reuse reduces the 30-frame logical-byte counter by 394,400 B and creates a 6.5076 µJ total budget for all additional unpriced residency costs (0.21692 µJ per completed frame on an arithmetic-average basis).

The evidence does not establish a real RVV-versus-matrix performance winner, real memory-transfer latency, physical DRAM behavior, a physical memory bottleneck, silicon power or energy efficiency, or whether SRAM residency is net beneficial on real hardware. Public binary distribution remains NO-GO under the existing [package provenance and release limitations](../../package-provenance-and-licensing.md). The M5 archive limitation is unchanged.

## Canonical evidence and implementation references

- M6.3d canonical manifest and provenance: [canonical artifact manifest](evidence/m6.3d-final/canonical-artifact-manifest.json), [provenance](evidence/m6.3d-final/provenance.json), and [saved study report](evidence/m6.3d-final/report.md).
- M6.3d per-candidate C++ records: [requests](evidence/m6.3d-final/requests/) and [results](evidence/m6.3d-final/results/); saved [summary JSON](evidence/m6.3d-final/summary.json) and [summary CSV](evidence/m6.3d-final/summary.csv).
- M8.0 canonical input: [manifest](../../../experiments/weight_residency_break_even/results/m8.0-3c76beb/manifest.json) and [study results](../../../experiments/weight_residency_break_even/results/m8.0-3c76beb/study.json); file integrity inventory: [SHA256SUMS.txt](../../../experiments/weight_residency_break_even/results/m8.0-3c76beb/SHA256SUMS.txt).
- M6 mapping implementation and contract: [gemm_mapping.cpp](../../../src/gemm_mapping.cpp), [gemm_mapping.hpp](../../../src/gemm_mapping.hpp), and [gemm_study_contract.cpp](../../../src/gemm_study_contract.cpp).
- M8 workload and mappings: [MNIST-12 profile](../../../reference_data/workloads/mnist12_profile.json), [profiled configuration](../../../configs/workloads/mnist12_profiled.conf), [no-residency mapping](../../../configs/mappings/mnist12_baseline.json), and [persistent-weight mapping](../../../configs/mappings/mnist12_persistent_weights.json). Their hashes match the exact-byte M8.0 provenance records.
- Accounting coverage and accepted research limitations: [power cost coverage](../../power-cost-coverage.md), [power accounting verification](../../power-accounting-verification.md), [research capability map](../../research-capability-map.md), [M7.3 research closure](../../architecture/M7_3_RESEARCH_CLOSURE.md), and [M9.0 closure](../../architecture/M9_0_SHARED_MEMORY_QOS_CLOSURE.md).
- Package distribution limits: [package provenance and licensing](../../package-provenance-and-licensing.md).
