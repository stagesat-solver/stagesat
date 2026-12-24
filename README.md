# StageSAT

A floating-point constraint solver via staged optimization.

## Installation from Package Repositories (Beta)

StageSAT requires Python 3.11–3.13 and Clang.

```bash
# Linux (Ubuntu/Debian)
sudo apt install clang python3-dev

# macOS
xcode-select --install
```

Install StageSAT from PyPI and test the installation:

```bash
python -m pip install stagesat==0.3.1

# For verdict and time
stagesat /path/to/input.smt2 --bench --time

# Only for verdict
stagesat /path/to/input.smt2 --bench
```

## Results

We evaluated StageSAT on the SMT-COMP'26 non-incremental `QF_FP` benchmark suite, covering all 20,590 satisfiable (`SAT`) benchmarks. StageSAT successfully returned `SAT` for 20,586 benchmarks (99.98%), while the remaining 4 were unsupported because they involve `Bool` variables.

The full experimental results are recorded in `Benchmarks/ref/qf_fp_smtcomp2026_stagesat.csv`.

## Build from source code (Dependencies)

StageSAT requires Python 3.11 or later. The commands below install its dependencies in a Conda environment.
Install the required dependencies:
```bash
conda create -n stagesat python=3.11

conda activate stagesat

pip install -r requirements.txt

sudo apt install clang
```

## Usage

First, compile the Cython extensions:
```bash
make cython
```

Run `make cython` again after editing any `.pyx` or `.pxi` file in `src/optimization/`.

**Run a benchmark**

Consider the benchmark at `examples/sin2.c.5.smt2`. The first command below compiles the benchmark into a C shared object. The second command invokes an optimization backend to solve the benchmark and reports the satisfiability verdict and the solve time in seconds.

```bash
make IN=examples/sin2.c.5.smt2

python stagesat.py --bench --time

# only for verdict
python stagesat.py --bench
```

To view debug information, run the following command instead:
```bash
python stagesat.py
```

## Benchmarks

The benchmark suites and reference results used in the StageSAT
paper are maintained in a separate repository:
[stagesat-benchmarks](https://github.com/stagesat-solver/stagesat-benchmarks).

### Download the benchmark suites

```bash
git submodule update --init Benchmarks
```

Alternatively, clone StageSAT together with its benchmark repository:

```bash
git clone --recurse-submodules https://github.com/stagesat-solver/stagesat.git
```

## Baselines

|                      Solver                      |                     Version / SHA Commit                     |
| :----------------------------------------------: | :----------------------------------------------------------: |
|    [XSat](https://github.com/zhoulaifu/xsat)     | [f757a7a](https://github.com/zhoulaifu/xsat/tree/f757a7af36953b8b9100c06dc59d342bf46ebb63) |
|    [goSAT](https://github.com/abenkhadra/gosat)     | [dd4bd30](https://github.com/abenkhadra/gosat/tree/dd4bd306119f2411dbda05514985ff94535f18ff) |
|    [Grater](https://github.com/grater-exp/grater-experiment)     | [e405648](https://github.com/grater-exp/grater-experiment/tree/e4056488f8b5664e433e66b301f98573f48ae61a) |
|    [JFS](https://github.com/mc-imperial/jfs)     | [c45b12c](https://github.com/mc-imperial/jfs/tree/c45b12c5383e0242099b645cac4376fb0216a60d) |
|       [cvc5](https://github.com/cvc5/cvc5)       | [v1.3.1](https://github.com/cvc5/cvc5/releases/tag/cvc5-1.3.1) |
| [Bitwuzla](https://github.com/bitwuzla/bitwuzla) | [v0.8.2](https://github.com/bitwuzla/bitwuzla/releases/tag/0.8.2) |
|       [Z3](https://github.com/Z3Prover/z3)       | [v4.8.12](https://github.com/Z3Prover/z3/releases/tag/z3-4.8.12) |
|       [MathSAT](https://mathsat.fbk.eu/)       | [v5.6.12](https://mathsat.fbk.eu/downloadall.html) |


