"""Two-player tic-tac-toe for the terminal.

Play: X starts. On your turn type the move as 'row col' (both 1-3, one line).
The board is printed after every move; the game announces 'X wins', 'O wins'
or a draw at the end.
"""


def winner(board):
    """Return 'X', 'O', 'draw' or None for a 3x3 board of 'X'/'O'/' '."""
    lines = []
    # rows and columns
    for i in range(3):
        lines.append(board[i])
        lines.append([board[0][i], board[1][i], board[2][i]])
    # diagonals
    lines.append([board[0][0], board[1][1], board[2][2]])
    lines.append([board[0][2], board[1][1], board[2][0]])
    for line in lines:
        if line[0] != ' ' and line[0] == line[1] == line[2]:
            return line[0]
    # no winner: draw if board is full, otherwise game continues
    for row in board:
        for cell in row:
            if cell == ' ':
                return None
    return 'draw'


def print_board(board):
    print()
    print('    1   2   3')
    for i, row in enumerate(board, start=1):
        print('  ' + ' | '.join(row) + f'   {i}')
        if i < 3:
            print('  ---+---+---')
    print()


def read_move(player, board):
    """Prompt until the current player enters a valid, free 'row col' move."""
    while True:
        try:
            raw = input(f"Player {player}, enter your move (row col): ").strip()
        except EOFError:
            print()
            raise SystemExit(0)
        parts = raw.replace(',', ' ').split()
        if len(parts) != 2:
            print("Please enter two numbers, e.g. '2 3'.")
            continue
        try:
            r, c = int(parts[0]), int(parts[1])
        except ValueError:
            print("Please use whole numbers from 1 to 3.")
            continue
        if not (1 <= r <= 3 and 1 <= c <= 3):
            print("Row and column must be between 1 and 3.")
            continue
        if board[r - 1][c - 1] != ' ':
            print("That square is already taken.")
            continue
        return r - 1, c - 1


def main():
    board = [[' '] * 3 for _ in range(3)]
    player = 'X'
    print("Tic-tac-toe! X starts. Enter moves as 'row col' (both 1-3).")
    print_board(board)
    while True:
        r, c = read_move(player, board)
        board[r][c] = player
        print_board(board)
        result = winner(board)
        if result is not None:
            if result == 'draw':
                print("It's a draw!")
            else:
                print(f"{result} wins")
            return
        player = 'O' if player == 'X' else 'X'


if __name__ == '__main__':
    main()
