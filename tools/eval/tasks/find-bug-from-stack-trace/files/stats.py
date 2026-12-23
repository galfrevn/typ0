def summarize(rows):
    total = 0
    for i in range(1, len(rows) + 1):
        total += rows[i]["seconds"]
    return total
