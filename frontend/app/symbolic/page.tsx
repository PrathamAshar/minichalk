"use client";

import { useMutation } from "@tanstack/react-query";
import { Braces, Loader2, Play } from "lucide-react";
import type { components } from "@/lib/schema";
import { api } from "@/lib/api";
import { Empty, ErrorState, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";

type Benchmark = components["schemas"]["SymbolicBenchmark"];
type SelectiveBenchmark = components["schemas"]["SelectiveBenchmark"];

export default function SymbolicExecution() {
  const run = useMutation({
    mutationFn: () => api<Benchmark>("/symbolic/benchmark", {}),
  });
  const selective = useMutation({
    mutationFn: () =>
      api<SelectiveBenchmark>("/symbolic/selective-benchmark", {}),
  });
  const hybrid = selective.data;
  const sparse = hybrid?.results.find((r) => r.review_fraction === 0.01);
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
      <section className="panel" style={{ marginTop: 24 }}>
        <div className="panel-heading">
          <h2>Selective fallback experiment</h2>
          <Button
            onClick={() => selective.mutate()}
            disabled={selective.isPending}
            size="sm"
          >
            {selective.isPending ? (
              <Loader2 className="spin" size={14} />
            ) : (
              <Play size={14} />
            )}
            {selective.isPending ? "Running…" : "Run selective benchmark"}
          </Button>
        </div>
        <div className="panel-foot">
          If only the escalated transactions require an unsupported helper, why
          interpret every row? Compile the numeric guard and ordinary path, send
          only escalated rows through Python, and scatter both outputs back to
          their original positions.
        </div>
        {selective.isError && (
          <ErrorState
            error={selective.error}
            retry={() => selective.mutate()}
          />
        )}
        {hybrid ? (
          <>
            {sparse && (
              <div
                className="selective-highlights"
                aria-label="One percent fallback benchmark"
              >
                <div>
                  <small>AT 1% PYTHON FALLBACK</small>
                  <strong>{sparse.speedup.toFixed(1)}×</strong>
                  <span>Speedup vs. full Python</span>
                </div>
                <div>
                  <small>COMPUTE TIME</small>
                  <strong>
                    {sparse.full_fallback_ms.toFixed(1)} →{" "}
                    {sparse.selective_ms.toFixed(1)} ms
                  </strong>
                  <span>Full fallback vs. selective</span>
                </div>
                <div>
                  <small>NATIVE EXECUTION</small>
                  <strong>{sparse.native_rows.toLocaleString("en-US")}</strong>
                  <span>
                    of {hybrid.rows.toLocaleString("en-US")} rows · max error{" "}
                    {sparse.max_absolute_error.toExponential(1)}
                  </span>
                </div>
              </div>
            )}
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>REVIEW RATE</th>
                    <th>NATIVE ROWS</th>
                    <th>PYTHON ROWS</th>
                    <th>FULL FALLBACK</th>
                    <th>SELECTIVE FALLBACK</th>
                    <th>SPEEDUP</th>
                    <th>MAX ABS. ERROR</th>
                  </tr>
                </thead>
                <tbody>
                  {hybrid.results.map((r) => (
                    <tr key={r.review_fraction}>
                      <td className="mono">
                        {Math.round(r.review_fraction * 100)}%
                      </td>
                      <td className="mono">
                        {r.native_rows.toLocaleString("en-US")}
                      </td>
                      <td className="mono">
                        {r.python_rows.toLocaleString("en-US")}
                      </td>
                      <td className="mono">
                        {r.full_fallback_ms.toFixed(3)} ms
                      </td>
                      <td className="mono">{r.selective_ms.toFixed(3)} ms</td>
                      <td className="mono">{r.speedup.toFixed(2)}×</td>
                      <td className="mono">
                        {r.max_absolute_error.toExponential(2)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="panel-foot">
              {hybrid.rows.toLocaleString("en-US")} synthetic rows per rate ·
              median of {hybrid.repeats} alternating runs. Both implementations
              invoke the same review policy; output parity is checked before
              timing.
            </div>
            <div className="symbolic-code-grid">
              <div>
                <div className="panel-heading">Conditional resolver</div>
                <pre className="symbolic-code">{hybrid.source}</pre>
              </div>
              <div>
                <div className="panel-heading">Guarded execution plan</div>
                <pre className="symbolic-code">{hybrid.plan}</pre>
              </div>
            </div>
          </>
        ) : (
          <Empty>
            {selective.isPending
              ? "Measuring five fallback rates…"
              : "Run the benchmark to measure how fallback density changes performance."}
          </Empty>
        )}
      </section>
    </>
  );
}
