"""Problems with what someone typed in a form, field by field.

A page gets ``problems``: field id → message, in the form's order. The template
(``_form.html``) lists them at the top, each linking to its field, and marks each
field: a red bar and border, its message under it, and the cursor on the first
one. Fields that must be filled in have a star in their label.
"""

from collections.abc import Callable


class FieldError(ValueError):
    """A ValueError about one field of a form.

    Attributes:
        field: The field's id in the page, e.g. ``"c-email"``.
    """

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def check(problems: dict[str, str], field: str, test: Callable[[], object], words: str = "") -> None:
    """Run ``test``; if it raises ValueError, record the problem against ``field``.

    Args:
        problems: Where problems are collected.
        field: The field's id in the page.
        test: The check; it raises ValueError when the value isn't right.
        words: What to say instead of the error's own message.
    """
    try:
        test()
    except ValueError as err:
        problems[field] = words or str(err)


def problem(err: ValueError, field: str = "") -> dict[str, str]:
    """One problem from an error: against the field a FieldError names, else ``field`` ("" = the whole form)."""
    return {getattr(err, "field", "") or field: str(err)}
