#!/usr/bin/env python3
"""Two-player terminal tic-tac-toe.

X starts. Each move is typed as 'row col' with both values 1-3 on one line.
The board is printed after every move, and the game ends with 'X wins',
'O wins' or 'Draw'.
"""


def winner(board):
    """Return 'X', 'O', 'draw' or None for a 3x3 board of 'X'/'O'/' '.

    None means the game is still undecided (empty cells remain and no
    player has completed a line).
    """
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

    for row in board:
        if ' ' in row:
            return None
    return 'draw'


def print_board(board):
    print()
    print('    1   2   3')
    for i, row in enumerate(board, start=1):
        print(f'  {i} {" | ".join(row)}')
        if i < 3:
            print('   ---+---+---')
    print()


def read_move(board, player):
    """Ask for a move until the player enters a valid, empty cell."""
    while True:
        raw = input(f"Player {player}, enter your move as 'row col' (1-3): ").strip()
        parts = raw.replace(',', ' ').split()
        if len(parts) != 2:
            print("Invalid input. Type two numbers, e.g. '2 3'.")
            continue
        try:
            row, col = int(parts[0]), int(parts[1])
        except ValueError:
            print('Invalid input. Use numbers 1-3.')
            continue
        if not (1 <= row <= 3 and 1 <= col <= 3):
            print('Row and column must be between 1 and 3.')
            continue
        if board[row - 1][col - 1] != ' ':
            print('That square is already taken.')
            continue
        return row - 1, col - 1


def play():
    board = [[' '] * 3 for _ in range(3)]
    player = 'X'
    print('Tic-tac-toe: X starts. Enter moves as row and column, 1-3.')
    print_board(board)

    while True:
        row, col = read_move(board, player)
        board[row][col] = player
        print_board(board)

        result = winner(board)
        if result == 'X':
            print('X wins')
            return
        if result == 'O':
            print('O wins')
            return
        if result == 'draw':
            print('Draw')
            return
        player = 'O' if player == 'X' else 'X'


if __name__ == '__main__':
    play()
