"""Two-player tic-tac-toe for the terminal.

Play: X starts. On each turn type the move as "row col" (both 1-3) on one
line, e.g. "2 3" for row 2, column 3. The board is printed after every move,
and the game announces "X wins", "O wins" or "draw" at the end.
"""


def winner(board):
    """Return 'X', 'O', 'draw' or None for a 3x3 board of 'X', 'O' or ' '.

    'X'/'O'  -> that player has three in a row
    'draw'   -> board full, no winner
    None     -> game still in progress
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
        if a == b == c and a in ('X', 'O'):
            return a

    if all(cell in ('X', 'O') for row in board for cell in row):
        return 'draw'
    return None


def print_board(board):
    print()
    for i, row in enumerate(board):
        print(' ' + ' | '.join(row))
        if i < 2:
            print('---+---+---')
    print()


def read_move(board, player):
    """Ask for a move until it is valid and on an empty square."""
    while True:
        raw = input(f"Player {player}, your move (row col): ").strip()
        parts = raw.replace(',', ' ').split()
        if len(parts) != 2:
            print("Please type two numbers, e.g. '2 3'.")
            continue
        try:
            row, col = int(parts[0]), int(parts[1])
        except ValueError:
            print("Please enter numbers 1-3.")
            continue
        if not (1 <= row <= 3 and 1 <= col <= 3):
            print("Row and column must be 1-3.")
            continue
        if board[row - 1][col - 1] != ' ':
            print("That square is already taken.")
            continue
        return row - 1, col - 1


def play():
    board = [[' ', ' ', ' '] for _ in range(3)]
    player = 'X'
    print_board(board)
    while True:
        row, col = read_move(board, player)
        board[row][col] = player
        print_board(board)
        result = winner(board)
        if result is not None:
            if result == 'draw':
                print("draw")
            else:
                print(f"{result} wins")
            return
        player = 'O' if player == 'X' else 'X'


if __name__ == '__main__':
    play()
