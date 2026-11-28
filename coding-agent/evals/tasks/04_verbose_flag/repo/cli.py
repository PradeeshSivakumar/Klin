import argparse

def parse(argv=None):
    p = argparse.ArgumentParser()
    return p.parse_args(argv)
