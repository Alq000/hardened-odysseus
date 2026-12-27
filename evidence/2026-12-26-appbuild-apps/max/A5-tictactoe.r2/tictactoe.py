"""Two-player tic-tac-toe for the terminal.

X starts. On your turn, type your move as 'row col' (both 1-3) on one line.
The board is printed after every move; the game ends by announcing
'X wins', 'O wins', or 'draw'.
"""


def winner(board):
    """Return 'X', 'O', 'draw', or None for a 3x3 board of 'X', 'O', ' '.

    'X'/'O' if that player has three in a row, 'draw' if the board is full
    with no winner, None if the game is still undecided.
    """
    lines = []
    lines.extend(board)  # rows
    for c in range(3):  # columns
        lines.append([board[0][c], board[1][c], board[2][c]])
    lines.append([board[0][0], board[1][1], board[2][2]])  # main diagonal
    lines.append([board[0][2], board[1][1], board[2][0]])  # anti-diagonal

    for line in lines:
        if line[0] != ' ' and line[0] == line[1] == line[2]:
            return line[0]

    if all(cell != ' ' for row in board for cell in row):
        return 'draw'
    return None


def print_board(board):
    print("   1   2   3")
    for i, row in enumerate(board, start=1):
        print(f" {i} " + " | ".join(row))
        if i < 3:
            print("   --+---+--")


def read_move(player, board):
    """Prompt until the player types a legal 'row col' move; return 0-based (row, col)."""
    while True:
        raw = input(f"{player}'s move (row col): ").strip()
        parts = raw.replace(',', ' ').split()
        if len(parts) != 2:
            print("Please type a move as 'row col' (numbers 1-3).")
            continue
        try:
            row, col = int(parts[0]), int(parts[1])
        except ValueError:
            print("Please use numbers 1-3, e.g. '2 3'.")
            continue
        if not (1 <= row <= 3 and 1 <= col <= 3):
            print("Row and column must each be 1-3.")
            continue
        if board[row - 1][col - 1] != ' ':
            print("That square is already taken.")
            continue
        return row - 1, col - 1


def main():
    board = [[' ', ' ', ' '] for _ in range(3)]
    print("Tic-tac-toe: X starts. Type moves as 'row col' (each 1-3).")
    print_board(board)
    player = 'X'
    while True:
        row, col = read_move(player, board)
        board[row][col] = player
        print_board(board)
        result = winner(board)
        if result == 'X':
            print("X wins")
            return
        if result == 'O':
            print("O wins")
            return
        if result == 'draw':
            print("draw")
            return
        player = 'O' if player == 'X' else 'X'


if __name__ == '__main__':
    main()
