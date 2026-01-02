# -*- coding: utf-8 -*-
from PyQt5.QtCore import Qt, QAbstractTableModel, QModelIndex
from datetime import datetime

class OPDSBooksModel(QAbstractTableModel):
    """Model for displaying OPDS books in a table"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.books = []
        self.headers = ['Title', 'Author(s)', 'Updated', 'Formats']
    
    def rowCount(self, parent=QModelIndex()):
        return len(self.books)
    
    def columnCount(self, parent=QModelIndex()):
        return len(self.headers)
    
    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        
        book = self.books[index.row()]
        col = index.column()
        
        if role == Qt.DisplayRole:
            if col == 0:  # Title
                return book.title
            elif col == 1:  # Authors
                return " & ".join(book.authors) if book.authors else ""
            elif col == 2:  # Updated
                if book.updated:
                    return book.updated.strftime("%Y-%m-%d %H:%M")
                return ""
            elif col == 3:  # Formats
                return ", ".join(book.formats.keys())
        
        elif role == Qt.ToolTipRole:
            if col == 0 and book.summary:  # Show summary as tooltip on title
                return book.summary
        
        elif role == Qt.UserRole:  # Store the book object for easy access
            return book
        
        return None
    
    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.headers[section]
        return None
    
    def setBooks(self, books):
        """Update the model with new books"""
        self.beginResetModel()
        self.books = books
        self.endResetModel()
    
    def sort(self, column, order):
        """Sort the books based on the selected column and order"""
        self.beginResetModel()
        
        def get_sort_key(book):
            if column == 0:  # Title
                return book.title.lower()
            elif column == 1:  # Author(s)
                authors = " & ".join(book.authors) if book.authors else ""
                return authors.lower()
            elif column == 2:  # Updated
                return book.updated or datetime.min
            elif column == 3:  # Formats
                return ", ".join(sorted(book.formats.keys())).lower()
            return ""
        
        self.books.sort(key=get_sort_key, reverse=(order == Qt.DescendingOrder))
        self.endResetModel()
    
    def getBook(self, row):
        """Get book at specific row"""
        if 0 <= row < len(self.books):
            return self.books[row]
        return None