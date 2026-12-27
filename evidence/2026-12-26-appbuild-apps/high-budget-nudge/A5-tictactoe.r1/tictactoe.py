"""Two-player tic-tac-toe for the terminal.

X starts. On each turn the player types a move as 'row col' (both 1-3,
separated by a space) on one line. The board is printed after every move,
and the game announces 'X wins', 'O wins' or 'Draw!' at the end.
"""


def winner(board):
    """Return 'X', 'O', 'draw', or None for a 3x3 board of 'X'/'O'/' '."""
    lines = []
    # Rows and columns
    for i in range(3):
        lines.append(board[i])
        lines.append([board[0][i], board[1][i], board[2][i]])
    # Diagonals
    lines.append([board[0][0], board[1][1], board[2][2]])
    lines.append([board[0][2], board[1][1], board[2][0]])
    for line in lines:
        if line[0] != ' ' and line[0] == line[1] == line[2]:
            return line[0]
    if all(cell != ' ' for row in board for cell in row):
        return 'draw'
    return None


def print_board(board):
    print()
    print('    1   2   3')
    print('  -------------')
    for i, row in enumerate(board, start=1):
        print(f'{i} | {row[0]} | {row[1]} | {row[2]} |')
        print('  -------------')


def read_move(board, player):
    """Prompt until the player enters a valid move; return (row, col) 0-based."""
    while True:
        try:
            raw = input(f"Player {player}, enter your move as 'row col': ").strip()
        except EOFError:
            print('\nInput closed - quitting.')
            raise SystemExit(0)
        parts = raw.replace(',', ' ').split()
        if len(parts) != 2:
            print('Please enter two numbers, e.g. 2 3.')
            continue
        try:
            row, col = int(parts[0]), int(parts[1])
        except ValueError:
            print('Move must be two integers, e.g. 2 3.')
            continue
        if not (1 <= row <= 3 and 1 <= col <= 3):
            print('Row and column must each be between 1 and 3.')
            continue
        r, c = row - 1, col - 1
        if board[r][c] != ' ':
            print('That square is already taken.')
            continue
        return r, c


def play():
    board = [[' '] * 3 for _ in range(3)]
    player = 'X'
    print_board(board)
    while True:
        r, c = read_move(board, player)
        board[r][c] = player
        print_board(board)
        result = winner(board)
        if result == 'X':
            print('X wins')
            return
        if result == 'O':
            print('O wins')
            return
        if result == 'draw':
            print('Draw!')
            return
        player = 'O' if player == 'X' else 'X'


if __name__ == '__main__':
    play()
