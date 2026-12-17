"""Scoring annotations. Never imported by a diagnostic arm."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Label:
    scenario: str
    injection: str
    confirmed_cause: str
    symptoms: tuple[str, ...]
    target: str
    control: object
    fault: object
    observed_fragment: str
    required_fields: tuple[str, ...] = ("primary_error.message",)
    status: str = "verified_by_paired_trial"

    @property
    def sufficiency(self) -> str:
        return "insufficient_for_target" if self.target == "unknown" else "supports_family_only"


REFUSED = ["net::ERR_CONNECTION_REFUSED"]
LABELS = {
    "P01": Label(
        "Click waits for a missing locator",
        "Change the button ID",
        "The selector no longer matches the single rendered button.",
        ("timeout", "locator_resolution"),
        "unknown",
        1,
        0,
        "waiting for locator",
    ),
    "P02": Label(
        "Click waits for visibility",
        "Set the hidden attribute",
        "The matching button remains hidden throughout the click.",
        ("timeout", "locator_resolution"),
        "actionability",
        True,
        False,
        "element is not visible",
    ),
    "P03": Label(
        "Click violates strictness",
        "Render a second identical matching button",
        "Two matches violate the single-target click contract.",
        ("strict_mode",),
        "locator_ambiguity",
        1,
        2,
        "resolved to 2 elements",
    ),
    "P04": Label(
        "Text assertion exhausts its wait",
        "Replace button text Go with Wait",
        "The rendered text differs from the fixed expected value.",
        ("assertion", "timeout"),
        "unknown",
        "Go",
        "Wait",
        "Actual value: Wait",
    ),
    "P05": Label(
        "Document navigation fails",
        "Abort the document request",
        "The route refuses the requested document.",
        ("navigation", "network"),
        "network_dependency",
        "ready",
        REFUSED,
        "net::ERR_CONNECTION_REFUSED",
    ),
    "P06": Label(
        "Click on a closed page",
        "Close the page immediately before clicking",
        "The target page was closed before the action.",
        ("execution_interruption",),
        "browser_environment",
        False,
        True,
        "has been closed",
    ),
    "P07": Label(
        "In-page fetch fails",
        "Abort only the same-origin fetch",
        "The route refuses the subresource request.",
        ("network",),
        "network_dependency",
        "ready",
        REFUSED,
        "Failed to fetch",
    ),
    "P08": Label(
        "Click waits for an enabled button",
        "Set the disabled attribute",
        "The matching visible button remains disabled.",
        ("timeout", "locator_resolution"),
        "actionability",
        True,
        False,
        "element is not enabled",
    ),
    "P09": Label(
        "Failed attempt with no retained error",
        "Withhold the error from P04",
        "The same P04 text mismatch occurred. Its diagnostic error was withheld.",
        ("insufficient_evidence",),
        "unknown",
        "Go",
        "Wait",
        "",
        (),
        "derived_from_verified_P04",
    ),
}
