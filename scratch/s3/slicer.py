def get_items(lst, start, end):
    """Return items from index start up to and including index end."""
    return lst[start:end]  # BUG: should be lst[start:end+1]
