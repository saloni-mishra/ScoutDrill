if __package__:
    from . import habits as habits_module
else:
    import habits as habits_module


def freshness(team_id):
    results = []
    for (champion, old_count, old_total, new_count, new_total,
         old_series, new_series) in habits_module.habits_with_series(team_id):
        if new_total < 5:
            status = "Not enough games"
        elif 4 * new_count * old_total >= 3 * old_count * new_total:
            status = "Still true"
        elif 10 * new_count * old_total >= 4 * old_count * new_total:
            status = "Fading"
        else:
            status = "Expired"
        results.append((champion, old_count, old_total, new_count, new_total,
                        status, old_series, new_series))
    return results


if __name__ == "__main__":
    print("LYON (54198)")
    for champion, old, old_total, new, new_total, status, old_series, new_series in freshness("54198"):
        print(f"{champion}: {old}/{old_total} -> {new}/{new_total} ({status}); old {', '.join(old_series)}; new {', '.join(new_series)}")