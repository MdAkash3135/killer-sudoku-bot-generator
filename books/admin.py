from django.contrib import admin

from .models import Book, Puzzle


class PuzzleInline(admin.TabularInline):
    model = Puzzle
    fields = ("number", "seed", "score", "verified")
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = True


@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    list_display = ("id", "display_title", "level", "quantity", "progress", "status", "created_at")
    list_filter = ("level", "status")
    search_fields = ("title",)
    readonly_fields = ("progress", "task_id", "started_at", "finished_at", "error")
    inlines = [PuzzleInline]


@admin.register(Puzzle)
class PuzzleAdmin(admin.ModelAdmin):
    list_display = ("id", "book", "number", "seed", "score", "verified")
    list_filter = ("book__level", "verified")
    readonly_fields = ("book", "number", "seed", "score", "verified", "data")
