"""Two-player tic-tac-toe for the terminal.

X always starts. Moves are typed as 'row col' (both 1-3) on one line.
The board is printed after each move, and the result ('X wins', 'O wins'
or a draw) is announced at the end.

winner(board) takes a 3x3 list of lists containing 'X', 'O' or ' ' and
returns 'X', 'O', 'draw' or None.
"""


def winner(board):
    """Return 'X', 'O', 'draw' or None for a 3x3 tic-tac-toe board."""
    lines = []
    # rows and columns
    for i in range(3):
        lines.append([board[i][0], board[i][1], board[i][2]])
        lines.append([board[0][i], board[1][i], board[2][i]])
    # diagonals
    lines.append([board[0][0], board[1][1], board[2][2]])
    lines.append([board[0][2], board[1][1], board[2][0]])

    for a, b, c in lines:
        if a == b == c and a in ('X', 'O'):
            return a

    full = all(cell in ('X', 'O') for row in board for cell in row)
    return 'draw' if full else None


def print_board(board):
    for i, row in enumerate(board):
        print(' ' + ' | '.join(row))
        if i < 2:
            print('-----------')


def read_move(player):
    """Prompt until the player enters a valid 'row col' move (1-3 each)."""
    while True:
        raw = input(f"Player {player}, enter your move as 'row col' (1-3): ").strip()
        parts = raw.replace(',', ' ').split()
        if len(parts) != 2:
            print("Please type exactly two numbers, e.g. 2 3.")
            continue
        try:
            row, col = int(parts[0]), int(parts[1])
        except ValueError:
            print("Please use numbers, e.g. 1 1.")
            continue
        if not (1 <= row <= 3 and 1 <= col <= 3):
            print("Row and column must be between 1 and 3.")
            continue
        return row - 1, col - 1


def play():
    board = [[' ' for _ in range(3)] for _ in range(3)]
    player = 'X'
    print("Welcome to tic-tac-toe! X starts.")
    print_board(board)

    while winner(board) is None:
        row, col = read_move(player)
        if board[row][col] != ' ':
            print("That square is already taken.")
            continue
        board[row][col] = player
        print()
        print_board(board)
        result = winner(board)
        if result is None:
            player = 'O' if player == 'X' else 'X'

    if result == 'draw':
        print("It's a draw!")
    else:
        print(f"{result} wins")


if __name__ == '__main__':
    play()
