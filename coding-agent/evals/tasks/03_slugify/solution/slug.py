def slugify(text: str) -> str:
    """Convert text to lowercase hyphen-separated slug, stripping spaces."""
    return "-".join(text.strip().lower().split())
