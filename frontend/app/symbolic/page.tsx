"use client";

import { useMutation } from "@tanstack/react-query";
import { Braces, Loader2, Play } from "lucide-react";
import type { components } from "@/lib/schema";
import { api } from "@/lib/api";
import { Empty, ErrorState, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";

type Benchmark = components["schemas"]["SymbolicBenchmark"];

export default function SymbolicExecution() {
  const run = useMutation({
    mutationFn: () => api<Benchmark>("/symbolic/benchmark", {}),
  });
  const result = run.data;
  const rows = Object.entries(result?.rows ?? {}).sort(
    ([a], [b]) => Number(a) - Number(b),
  );
  return (
    <>
      <PageHeader
        eyebrow="EXECUTION EXPERIMENT"
        title="Symbolic execution"
        description="One Python fraud resolver, two execution paths: row-wise Python and native column kernels."
        action={
          <Button onClick={() => run.mutate()} disabled={run.isPending}>
            {run.isPending ? (
              <Loader2 className="spin" size={14} />
            ) : (
              <Play size={14} />
            )}
            {run.isPending ? "Running…" : "Run benchmark"}
          </Button>
        }
      />
      <div className="overview-banner">
        <div>
          <span className="subtle-tag">
            <span className="dot blue" /> EXPERIMENTAL
          </span>
          <h2>Compile once. Compute a whole column.</h2>
          <p>
            Parse a trusted scalar function, lower its numeric AST to an
            expression tree, then execute NumPy kernels over synthetic feature
            batches.
          </p>
          <p>
            Unsupported code falls back to Python. The original online DAG is
            unchanged.
          </p>
          <a
            className="text-link"
            href="https://chalk.ai/blog/symbolic-python-interpreter"
            target="_blank"
            rel="noreferrer"
          >
            Inspired by Chalk&apos;s symbolic interpreter
          </a>
        </div>
        <div className="mini-architecture">
          <span>
            <Braces size={15} /> Python AST
          </span>
          <i />
          <span>Expression tree</span>
          <i />
          <span className="accent">NumPy columns</span>
          <small>
            PARSE <b>→</b> LOWER <b>→</b> EXECUTE
          </small>
        </div>
      </div>
      {run.isError && (
        <ErrorState error={run.error} retry={() => run.mutate()} />
      )}
      <section className="panel">
        <div className="panel-heading">
          <h2>Measured execution time</h2>
          <span className="muted">
            {result ? `${result.repeats} runs · median` : "Run to measure"}
          </span>
        </div>
        {result ? (
          <>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>ROWS</th>
                    <th>SCALAR PYTHON</th>
                    <th>NUMPY NATIVE</th>
                    <th>SPEEDUP</th>
                    <th>MAX ABS. ERROR</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(([n, timing]) => (
                    <tr key={n}>
                      <td className="mono">
                        {Number(n).toLocaleString("en-US")}
                      </td>
                      <td className="mono">
                        {timing.python_median_ms.toFixed(4)} ms
                      </td>
                      <td className="mono">
                        {timing.numpy_median_ms.toFixed(4)} ms
                      </td>
                      <td className="mono">{timing.speedup.toFixed(2)}×</td>
                      <td className="mono">
                        {timing.max_absolute_error.toExponential(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="panel-foot">
              Compile: {result.compile_ms.toFixed(3)} ms · Python{" "}
              {result.python} · NumPy {result.numpy} · {result.machine}.
              Synthetic float64 columns; excludes data retrieval, HTTP and
              compilation from both execution timings. Output parity checked
              before timing.
            </div>
          </>
        ) : (
          <Empty>
            {run.isPending
              ? "Computing both paths on identical input batches…"
              : "No benchmark has been run yet."}
          </Empty>
        )}
      </section>
      {result && (
        <div className="symbolic-code-grid">
          <section className="panel">
            <div className="panel-heading">
              <h2>01 · Scalar Python source</h2>
            </div>
            <pre className="symbolic-code">{result.source}</pre>
          </section>
          <section className="panel">
            <div className="panel-heading">
              <h2>02 · Lowered native expression</h2>
            </div>
            <pre className="symbolic-code">{result.expression}</pre>
            <div className="panel-foot">
              Arithmetic is executed over arrays by native kernels, not by a
              Python call for every row. The AST itself does not bypass the GIL.
            </div>
          </section>
        </div>
      )}
    </>
  );
}
