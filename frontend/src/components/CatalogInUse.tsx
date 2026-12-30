import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../lib/api";

/** Names the catalogs the assistant is using, linking to where to change them. */
export function CatalogInUse() {
  const { data } = useQuery({ queryKey: ["catalogs"], queryFn: api.catalogs });
  if (!data) return null;

  const names = data.everything
    ? ["Everything"]
    : data.catalogs
        .filter((catalog) => data.selected.includes(catalog.key))
        .map((catalog) => catalog.name);
  if (names.length === 0) names.push("None");

  return (
    <>
      <span>·</span>
      <Link
        to="/settings?tab=catalogs"
        title={`${names.join(", ")}. Click to change what the assistant works with.`}
        className="truncate hover:text-slate-700 hover:underline dark:hover:text-slate-200"
      >
        {names.length > 1 ? "Catalogs" : "Catalog"}: {names.join(", ")}
      </Link>
    </>
  );
}
