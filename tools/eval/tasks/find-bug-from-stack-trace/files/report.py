from stats import summarize


def main():
    rows = [
        {"name": "a", "seconds": 3},
        {"name": "b", "seconds": 5},
        {"name": "c", "seconds": 7},
    ]
    print(summarize(rows))


if __name__ == "__main__":
    main()
