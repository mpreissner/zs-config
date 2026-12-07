import { apiFetch, getAuthHeaders } from "./client";

export interface CompareSide {
  id: number;
  name: string;
  imported_at: string | null;
}

export interface CompareMetaField {
  field: string;
  a: unknown;
  b: unknown;
}

export interface CompareChange extends CompareMetaField {
  /** For lists, `a` and `b` hold only the entries unique to that side. */
  list: boolean;
}

export interface CompareObject {
  name: string;
  managed: boolean;
}

export interface CompareType {
  type: string;
  identical: number;
  meta_mismatch: { name_a: string; name_b: string; fields: CompareMetaField[] }[];
  functional_diff: (CompareObject & { changes: CompareChange[]; meta: CompareMetaField[] })[];
  only_a: CompareObject[];
  only_b: CompareObject[];
  order_diff: { name: string; order_a: number; order_b: number }[];
}

export type CompareCategory =
  | "identical"
  | "meta_mismatch"
  | "functional_diff"
  | "only_a"
  | "only_b"
  | "order_diff";

export interface CompareResult {
  tenant_a: CompareSide;
  tenant_b: CompareSide;
  summary: Record<CompareCategory, number>;
  types: CompareType[];
  not_compared: { type: string; a: string | null; b: string | null }[];
}

export type CompareProduct = "zia" | "zpa";

const query = (a: number, b: number) => `tenant_a=${a}&tenant_b=${b}`;

export const fetchComparison = (
  product: CompareProduct,
  a: number,
  b: number
): Promise<CompareResult> => apiFetch<CompareResult>(`/api/v1/compare/${product}?${query(a, b)}`);

export async function downloadComparisonReport(
  product: CompareProduct,
  a: number,
  b: number
): Promise<void> {
  const res = await fetch(`/api/v1/compare/${product}/report?${query(a, b)}`, {
    headers: getAuthHeaders(),
    credentials: "include",
  });
  if (!res.ok) throw new Error("Report download failed");
  const filename = res.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1];
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename ?? `${product}-compare.html`;
  link.click();
  URL.revokeObjectURL(url);
}
