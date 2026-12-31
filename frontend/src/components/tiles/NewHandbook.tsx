import { cx } from "../../styles/tiles/cx.ts";

const c = cx();

interface NewHandbookProps {
  /** The handbook in use now, e.g. "2025/2026"; null until it is known. */
  year: string | null;
  /** The handbook the saved results come from; null when they don't say. */
  oldYear: string | null;
  listCount: number;
  onUpdate: () => void;
  onEdit: () => void;
}

/** Shown in place of results made with an older handbook: one click runs the same search with the new one. */
export function NewHandbook({ year, oldYear, listCount, onUpdate, onEdit }: NewHandbookProps) {
  const book = year && year !== oldYear ? `The ${year} handbook` : "A new handbook";
  return (
    <section className={c("box wait")}>
      <p className={c("kick")}>New courses, updated places</p>
      <h1>{book} is here</h1>
      <p>
        Your results were made with an older book. Your answers are saved, so you don’t need to fill in the form again.
        {listCount > 0 && ` Your list of ${listCount} ${listCount === 1 ? "course" : "courses"} is kept too.`}
      </p>
      <div className={c("row")}>
        <button type="button" className={c("btn")} onClick={onUpdate}>
          Update my results <i aria-hidden="true">→</i>
        </button>
        <button type="button" className={c("btn line")} onClick={onEdit}>
          Change my answers
        </button>
      </div>
    </section>
  );
}
