#!/usr/bin/env python3
"""Two-player tic-tac-toe for the terminal.

X starts. Moves are entered as "row col" (both 1-3) on one line.
The board is printed after each move, and at the end the game
announces "X wins", "O wins" or "Draw".
"""


def winner(board):
    """Return 'X', 'O', 'draw' or None for a 3x3 board of 'X'/'O'/' '.

    'X' or 'O' when that player has three in a row (row, column or
    diagonal), 'draw' when the board is full with no winner, and None
    while empty cells remain and nobody has won yet.
    """
    lines = []
    for i in range(3):
        lines.append(board[i])            # row i
        lines.append([board[0][i], board[1][i], board[2][i]])  # column i
    lines.append([board[0][0], board[1][1], board[2][2]])      # main diagonal
    lines.append([board[2][0], board[1][1], board[0][2]])      # anti-diagonal

    for a, b, c in lines:
        if a == b == c and a != ' ':
            return a

    if any(cell == ' ' for row in board for cell in row):
        return None
    return 'draw'


def format_board(board):
    """Return the board as a printable string with 1-based labels."""
    lines = ['    1   2   3']
    for i, row in enumerate(board):
        lines.append(f'{i + 1}   ' + ' | '.join(row))
        if i < 2:
            lines.append('   ---+---+---')
    return '\n'.join(lines)


def read_move(player, board):
    """Prompt until `player` enters a legal 'row col' move."""
    while True:
        raw = input(f'{player}, enter your move as row col (each 1-3): ')
        parts = raw.replace(',', ' ').split()
        if len(parts) != 2:
            print('Please type the move as two numbers, e.g. "2 3".')
            continue
        try:
            row, col = int(parts[0]), int(parts[1])
        except ValueError:
            print('Moves are numbers: row col, each from 1 to 3.')
            continue
        if not (1 <= row <= 3 and 1 <= col <= 3):
            print('Row and column must each be between 1 and 3.')
            continue
        r, c = row - 1, col - 1
        if board[r][c] != ' ':
            print('That square is already taken; pick an empty one.')
            continue
        return r, c


def main():
    board = [[' ', ' ', ' '] for _ in range(3)]
    player = 'X'

    print('Tic-tac-toe: two players take turns. X starts.')
    print(format_board(board))

    while True:
        r, c = read_move(player, board)
        board[r][c] = player
        print()
        print(format_board(board))
        print()

        result = winner(board)
        if result is not None:
            print('Draw' if result == 'draw' else f'{result} wins')
            break
        player = 'O' if player == 'X' else 'X'


if __name__ == '__main__':
    main()
