import os
import random
import sys
import time
from itertools import product


crit_chance = 5
luck_bonus = 1

combinations = {total: [] for total in range(1, 22)}
for reels in product(range(8), repeat=3):
    if sum(reels):
        combinations[sum(reels)].append(reels)


def critical_percent(luck=0):
    if not 0 <= crit_chance <= 100:
        raise ValueError("Укажи crit_chance от 0 до 100")
    return min(100, crit_chance + luck * luck_bonus)


def roll_d21(luck=0):
    if random.random() < critical_percent(luck) / 100:
        total = random.randint(20, 21)
    else:
        total = random.randint(1, 19)
    return random.choice(combinations[total])


def outcome(total):
    if not 1 <= total <= 21:
        raise ValueError("Результат d21 должен быть от 1 до 21")
    if total <= 2:
        return "Критический провал"
    if total <= 5:
        return "Провал"
    if total <= 16:
        return "Успех"
    if total <= 19:
        return "Хороший успех"
    return "Критический успех"


def can_animate():
    if not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return False
    if os.get_terminal_size().columns <= 16:
        return False
    if os.name == "nt":
        import ctypes
        import msvcrt
        console = ctypes.windll.kernel32
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdout.fileno()))
        mode = ctypes.c_ulong()
        if not console.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(console.SetConsoleMode(handle, mode.value | 4))
    return True


def draw(reels):
    a, b, c = reels
    print(f"\r║  [{a}][{b}][{c}]   ║", end="", flush=True)


def spin(luck=0):
    reels = roll_d21(luck)
    total = sum(reels)
    score = f"Итог: {total}"
    result = outcome(total).replace("Критический", "Крит.")

    print("╔═ D21 кубик ══╗")
    if can_animate():
        draw((0, 0, 0))
        print("\n╚══════════════╝", end="\r\033[1A", flush=True)
        time.sleep(0.15)
        for frame in range(24):
            visible = [
                value if frame >= stop else random.randint(0, 7)
                for value, stop in zip(reels, (10, 17, 24))
            ]
            draw(visible)
            time.sleep(0.025 + frame * 0.003)
    draw(reels)
    if sys.stdout.isatty():
        time.sleep(0.25)
    print()
    print(f"║{score:^14}║")
    print(f"║{result:^14}║")
    print("╚══════════════╝")

    return total


def main():
    while True:
        if input("Нажмите Enter чтобы прокрутить кубик.") == "":
            spin()


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print()
