import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { fetchTenants } from "../api/tenants";
import {
  CompareCategory,
  CompareProduct,
  CompareType,
  downloadComparisonReport,
  fetchComparison,
} from "../api/compare";
import ErrorMessage from "../components/ErrorMessage";
import LoadingSpinner from "../components/LoadingSpinner";
import { formatDateTime } from "../utils/time";

const COLUMNS: [CompareCategory, string][] = [
  ["identical", "Identical"],
  ["meta_mismatch", "Metadata mismatch"],
  ["functional_diff", "Functional difference"],
  ["only_a", "Only in A"],
  ["only_b", "Only in B"],
  ["order_diff", "Order differs"],
];

const label = (type: string) => {
  const text = type.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

const count = (entry: CompareType, key: CompareCategory) =>
  key === "identical" ? entry.identical : entry[key].length;

const show = (value: unknown) => {
  if (value === null || value === undefined || value === "") return "not set";
  if (Array.isArray(value) && value.every((v) => typeof v === "string"))
    return value.length ? value.join(", ") : "not set";
  return typeof value === "string" ? value : JSON.stringify(value);
};

function Detail({ entry, a, b }: { entry: CompareType; a: string; b: string }) {
  return (
    <div className="space-y-3 px-3 py-3 text-sm bg-gray-50">
      {entry.functional_diff.map((diff, i) => (
        <div key={i}>
          <p className="font-medium text-gray-800">
            {diff.name}
            {diff.managed && <span className="ml-2 text-xs text-gray-400">Zscaler-managed</span>}
          </p>
          <ul className="ml-4 text-gray-600 break-all">
            {[...diff.changes, ...diff.meta].map((change) => (
              <li key={change.field}>
                <span className="font-mono text-xs">{change.field}</span>: {a}: {show(change.a)} |{" "}
                {b}: {show(change.b)}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {entry.meta_mismatch.map((item, i) => (
        <p key={i} className="text-gray-600 break-all">
          <span className="font-medium text-gray-800">{item.name_a}</span> is functionally
          identical with a metadata mismatch:{" "}
          {item.fields.map((f) => `${f.field} (${show(f.a)} | ${show(f.b)})`).join("; ")}
        </p>
      ))}
      {(
        [
          [a, entry.only_a],
          [b, entry.only_b],
        ] as const
      ).map(
        ([tenant, items], i) =>
          items.length > 0 && (
            <p key={i} className="text-gray-600 break-all">
              <span className="font-medium text-gray-800">Only in {tenant}:</span>{" "}
              {items.map((o) => o.name).join(", ")}
            </p>
          )
      )}
      {entry.order_diff.length > 0 && (
        <p className="text-gray-600">
          <span className="font-medium text-gray-800">Different order:</span>{" "}
          {entry.order_diff.map((o) => `${o.name} (${o.order_a} | ${o.order_b})`).join(", ")}
        </p>
      )}
    </div>
  );
}

const PRODUCTS: [CompareProduct, string][] = [
  ["zia", "ZIA"],
  ["zpa", "ZPA"],
];

export default function ComparePage() {
  const [product, setProduct] = useState<CompareProduct>("zia");
  const [tenantA, setTenantA] = useState<number | "">("");
  const [tenantB, setTenantB] = useState<number | "">("");
  const [pair, setPair] = useState<[number, number] | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const { data: tenants } = useQuery({
    queryKey: ["tenants"],
    queryFn: fetchTenants,
    staleTime: 60_000,
  });

  const comparison = useQuery({
    queryKey: ["compare", product, pair?.[0], pair?.[1]],
    queryFn: () => fetchComparison(product, pair![0], pair![1]),
    enabled: pair !== null,
    retry: false,
  });

  const download = useMutation({
    mutationFn: ([a, b]: [number, number]) => downloadComparisonReport(product, a, b),
  });

  const sorted = [...(tenants ?? [])].sort((x, y) => x.name.localeCompare(y.name));
  const ready = tenantA !== "" && tenantB !== "" && tenantA !== tenantB;
  const result = comparison.data;

  const picker = (title: string, value: number | "", set: (v: number | "") => void) => (
    <label className="text-sm text-gray-600">
      {title}
      <select
        className="mt-1 block w-64 rounded-md border border-gray-300 px-2 py-1.5 text-sm"
        value={value}
        onChange={(e) => set(e.target.value ? Number(e.target.value) : "")}
      >
        <option value="">Select a tenant</option>
        {sorted.map((t) => (
          <option key={t.id} value={t.id}>
            {t.name}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-gray-900">Compare tenants</h1>
        <p className="text-sm text-gray-500">
          Functional differences between the last imported configurations.
        </p>
      </div>

      <div className="flex gap-6 border-b border-gray-200">
        {PRODUCTS.map(([key, title]) => (
          <button
            key={key}
            className={`-mb-px border-b-2 pb-2 text-sm font-medium ${
              product === key
                ? "border-zs-500 text-zs-500"
                : "border-transparent text-gray-500 hover:text-gray-700"
            }`}
            aria-current={product === key ? "page" : undefined}
            onClick={() => {
              setProduct(key);
              setOpen(null);
              download.reset();
            }}
          >
            {title}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-end gap-3">
        {picker("Tenant A", tenantA, setTenantA)}
        {picker("Tenant B", tenantB, setTenantB)}
        <button
          className="rounded-md bg-zs-500 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          disabled={!ready || comparison.isFetching}
          onClick={() => {
            const next: [number, number] = [tenantA as number, tenantB as number];
            if (pair && pair[0] === next[0] && pair[1] === next[1]) comparison.refetch();
            else setPair(next);
            setOpen(null);
          }}
        >
          Compare
        </button>
        {result && pair && (
          <button
            className="rounded-md border border-gray-300 px-4 py-1.5 text-sm font-medium text-gray-700 disabled:opacity-50"
            disabled={download.isPending}
            onClick={() => download.mutate(pair)}
          >
            Download report
          </button>
        )}
      </div>

      {comparison.isFetching && <LoadingSpinner />}
      {comparison.error && <ErrorMessage message={comparison.error.message} />}
      {download.error && <ErrorMessage message={download.error.message} />}

      {result && !comparison.isFetching && (
        <>
          <p className="text-sm text-gray-500">
            A: {result.tenant_a.name}
            {result.tenant_a.imported_at &&
              `, imported ${formatDateTime(result.tenant_a.imported_at)}`}
            . B: {result.tenant_b.name}
            {result.tenant_b.imported_at &&
              `, imported ${formatDateTime(result.tenant_b.imported_at)}`}
            . The downloaded report opens in any browser; print it to save a PDF.
          </p>
          <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-left text-gray-600">
                <tr>
                  <th className="px-3 py-2">Area</th>
                  {COLUMNS.map(([key, title]) => (
                    <th key={key} className="px-3 py-2 text-right">
                      {title}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {result.types.map((entry) => {
                  const differs = COLUMNS.slice(1).some(([key]) => count(entry, key) > 0);
                  return [
                    <tr key={entry.type}>
                      <td className="px-3 py-1.5">
                        {differs ? (
                          <button
                            className="text-zs-500 hover:underline"
                            aria-expanded={open === entry.type}
                            onClick={() => setOpen(open === entry.type ? null : entry.type)}
                          >
                            {label(entry.type)}
                          </button>
                        ) : (
                          label(entry.type)
                        )}
                      </td>
                      {COLUMNS.map(([key]) => (
                        <td key={key} className="px-3 py-1.5 text-right tabular-nums">
                          {count(entry, key)}
                        </td>
                      ))}
                    </tr>,
                    open === entry.type && (
                      <tr key={`${entry.type}-detail`}>
                        <td colSpan={COLUMNS.length + 1}>
                          <Detail entry={entry} a={result.tenant_a.name} b={result.tenant_b.name} />
                        </td>
                      </tr>
                    ),
                  ];
                })}
              </tbody>
              <tfoot className="bg-gray-50 font-medium">
                <tr>
                  <td className="px-3 py-2">Total</td>
                  {COLUMNS.map(([key]) => (
                    <td key={key} className="px-3 py-2 text-right tabular-nums">
                      {result.summary[key]}
                    </td>
                  ))}
                </tr>
              </tfoot>
            </table>
          </div>
          {result.not_compared.length > 0 && (
            <p className="text-sm text-gray-500">
              Not compared (unavailable or failed in at least one tenant):{" "}
              {result.not_compared.map((n) => label(n.type)).join(", ")}
            </p>
          )}
        </>
      )}
    </div>
  );
}
