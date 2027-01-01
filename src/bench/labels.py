"""Hand labels: a person's verdicts, used to check that the judge can be trusted."""

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from bench.scoring import TrialResult


class LabelError(Exception):
    """The labels file is missing, invalid or not finished."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Label(_Strict):
    case: int
    trial: int
    label: Literal["pass", "fail", "unknown"]


class Labels(_Strict):
    run: str  # the name of the run file the labels are about
    labels: list[Label]


def load_labels(path: Path, run: Path) -> list[Label]:
    try:
        labels = Labels.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except OSError as error:
        raise LabelError(f"cannot read {path}: {error.strerror}") from None
    except yaml.YAMLError as error:
        raise LabelError(f"{path}: {error}") from None
    except ValidationError as error:
        first = error.errors()[0]
        place = ".".join(str(part) for part in first["loc"])
        message = f"{path}: {place}: {first['msg']} ({error.error_count()} problems)"
        raise LabelError(message) from None
    if labels.run != run.name:
        raise LabelError(f"{path} is about {labels.run}, not {run.name}")
    return labels.labels


def render_agreement(labels: Sequence[Label], results: Sequence[TrialResult]) -> str:
    """Compare the judge with the labels, and show its reason wherever they differ."""
    by_trial = {(result.case_id, result.trial): result for result in results}
    agreed = 0
    lines = ["case  trial  you      judge"]
    for label in labels:
        result = by_trial.get((label.case, label.trial))
        judgement = result.judgement if result else None
        verdict = judgement.verdict if judgement else "no verdict"
        same = verdict == label.label
        agreed += same
        marker = "" if same else "  <-- differs"
        lines.append(f"{label.case:>4}  {label.trial:>5}  {label.label:<7}  {verdict}{marker}")
        if not same:
            details = [judgement.reason] if judgement else result.problems if result else []
            lines += [f"       - {detail}" for detail in details]
    lines += ["", f"The judge agrees with {agreed} of {len(labels)} labels"]
    return "\n".join(lines)
