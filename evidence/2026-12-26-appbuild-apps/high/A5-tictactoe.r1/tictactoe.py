"""Two-player tic-tac-toe for the terminal, plus a reusable winner() helper.

Play: run `python3 tictactoe.py`. X starts. On each turn, type the move as
'row col' (both 1-3) on one line, e.g. `2 3`.
"""


def print_board(board):
    """Print the 3x3 board in a readable form."""
    print()
    for r in range(3):
        print(" " + " | ".join(board[r]))
        if r < 2:
            print("---+---+---")
    print()


def winner(board):
    """Return 'X' or 'O' if that player has three in a row, 'draw' if the
    board is full with no winner, or None if the game is still open.

    `board` is a 3x3 list of lists containing 'X', 'O' or ' '.
    """
    lines = []
    # Rows and columns
    for i in range(3):
        lines.append([board[i][0], board[i][1], board[i][2]])
        lines.append([board[0][i], board[1][i], board[2][i]])
    # Diagonals
    lines.append([board[0][0], board[1][1], board[2][2]])
    lines.append([board[0][2], board[1][1], board[2][0]])

    for a, b, c in lines:
        if a == b == c and a in ("X", "O"):
            return a

    if all(cell in ("X", "O") for row in board for cell in row):
        return "draw"
    return None


def parse_move(line):
    """Parse 'row col' input. Returns (row, col) 0-based, or None if invalid."""
    parts = line.split()
    if len(parts) != 2:
        return None
    try:
        row, col = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if not (1 <= row <= 3 and 1 <= col <= 3):
        return None
    return (row - 1, col - 1)


def play():
    """Run one interactive two-player game in the terminal."""
    board = [[" ", " ", " "] for _ in range(3)]
    player = "X"
    print("Tic-tac-toe! X starts. Enter moves as 'row col' (both 1-3).")

    while True:
        print_board(board)
        while True:
            try:
                line = input(f"Player {player}, your move (row col): ").strip()
            except EOFError:
                print("\nInput ended — game aborted.")
                return
            move = parse_move(line)
            if move is None:
                print("Invalid move. Enter two numbers 1-3 like '2 3'.")
                continue
            row, col = move
            if board[row][col] != " ":
                print("That square is already taken. Try again.")
                continue
            break

        board[row][col] = player
        result = winner(board)
        print_board(board)

        if result == "draw":
            print("Draw! Nobody wins.")
            return
        if result in ("X", "O"):
            print(f"{result} wins!")
            return
        player = "O" if player == "X" else "X"


if __name__ == "__main__":
    play()
