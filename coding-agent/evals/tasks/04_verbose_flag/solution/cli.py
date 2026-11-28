import argparse

def parse(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--verbose", action="store_true")
    return p.parse_args(argv)
