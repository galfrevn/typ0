import json
import sys


def summarize(text):
    raise NotImplementedError("summarize is not implemented")


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python3 parse_log.py LOGFILE")
    with open(sys.argv[1], encoding="utf-8") as handle:
        result = summarize(handle.read())
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
