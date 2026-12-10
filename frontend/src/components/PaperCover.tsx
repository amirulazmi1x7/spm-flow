// A paper's cover: page 1 of its question PDF, or a drawn cover ("SELANGOR 2025 / BIOLOGI /
// Kertas 2") when the paper has no pages or the image fails. Decorative: the paper's name is
// always in nearby text. DESIGN.md §4.10, §4.11; docs/plans/redesign-library.md Decision 5.
import { useState } from "react";
import type { Schemas } from "../api/client";

type Paper = Schemas["PaperOut"];

export function PaperCover({ paper, size }: { paper: Paper; size: "sm" | "lg" }) {
  const [failed, setFailed] = useState(false);
  const showImage = paper.question_page_count > 0 && !failed;
  return (
    <span className={`paper-cover ${size}`} aria-hidden="true">
      {showImage ? (
        <img
          src={`/api/papers/${paper.id}/pages/1`}
          alt=""
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
        />
      ) : (
        <span className="paper-cover-drawn">
          {size === "lg" && (
            <span className="paper-cover-top">
              <span>SULIT</span>
              <span>4551/2</span>
            </span>
          )}
          <span className="paper-cover-src">
            {paper.source.toUpperCase()} {paper.year}
          </span>
          <span className="paper-cover-subject">BIOLOGI</span>
          <span className="paper-cover-kertas">Kertas 2</span>
        </span>
      )}
    </span>
  );
}
