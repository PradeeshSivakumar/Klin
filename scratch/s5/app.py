def foo(x, y):
    """Add two numbers."""
    return x + y


def greet(name):
    """Greet using foo to combine codes."""
    code = foo(ord(name[0]), ord(name[-1]))
    return f"Hello {name}, code={code}"


if __name__ == "__main__":
    print(foo(1, 2))
    print(greet("Alice"))
