"""数据库层：所有数据库操作都放在这个包里，业务代码只调用这里导出的函数。"""

from .models import AnswerLog, Article, User, UserWord, Word, to_dict
from .queries import (
    add_article,
    add_words,
    article_by_id,
    article_by_url,
    cloze_distractors,
    count_articles,
    count_by_exam,
    count_due,
    count_user_words,
    due_cards,
    exam_book_stats,
    existing_heads,
    get_user,
    heads_tagged,
    import_exam_words,
    known_heads,
    meanings_like,
    meanings_other_than,
    new_words,
    recent_articles,
    recent_learned,
    save_review,
    seed_if_empty,
    update_profile,
    user_word,
    word_by_head,
    word_forms,
    words_by_heads,
    words_in_exam,
)
from .session import Session, init_db

__all__ = [
    "AnswerLog", "Article", "Session", "User", "UserWord", "Word", "to_dict",
    "init_db",
    "add_article", "add_words", "article_by_id", "article_by_url", "cloze_distractors",
    "count_articles", "count_by_exam", "count_due", "count_user_words", "due_cards",
    "exam_book_stats", "existing_heads", "get_user", "heads_tagged", "import_exam_words",
    "known_heads", "meanings_like", "meanings_other_than", "new_words", "recent_articles",
    "recent_learned", "save_review", "seed_if_empty", "update_profile", "user_word",
    "word_by_head", "word_forms", "words_by_heads", "words_in_exam",
]

from .models import ArticleStatus, ModelAnswer, SavedExerciseSet, UserSetting
from .queries import (
    add_answer_log,
    add_model_answer,
    answered_choices,
    article_statuses,
    articles_with_text,
    exercise_set_by_id,
    get_model_answer,
    get_setting,
    latest_exercise_set,
    restore_articles,
    save_exercise_set,
    set_article_favorite,
    set_due_today,
    set_setting,
    skip_articles,
    word_by_id,
)

__all__ += [
    "ArticleStatus", "ModelAnswer", "SavedExerciseSet", "UserSetting",
    "add_answer_log", "add_model_answer", "answered_choices", "article_statuses", "articles_with_text",
    "exercise_set_by_id", "get_model_answer", "get_setting", "latest_exercise_set", "restore_articles",
    "save_exercise_set", "set_article_favorite", "set_due_today", "set_setting",
    "skip_articles", "word_by_id",
]

from .models import Book, BookChapter, BookHighlight, BookPage, BookWord
from .queries import (
    add_book,
    add_book_mark,
    add_study_word,
    book_by_id,
    book_chapters,
    book_marks,
    book_pages,
    book_page_text,
    book_page_texts,
    book_words,
    save_book_blocks,
    delete_book,
    delete_book_mark,
    existing_book_ids,
    fail_book_parse,
    finish_book_parse,
    list_books,
    save_book_position,
    set_book_layout,
    update_book_mark,
    update_book_progress,
)

__all__ += [
    "Book", "BookChapter", "BookHighlight", "BookPage", "BookWord",
    "add_book", "add_book_mark", "add_study_word", "book_by_id", "book_chapters", "book_marks",
    "book_pages", "book_page_text", "book_page_texts", "book_words", "save_book_blocks", "delete_book", "delete_book_mark", "existing_book_ids",
    "fail_book_parse", "finish_book_parse", "list_books", "save_book_position", "set_book_layout",
    "update_book_mark", "update_book_progress",
]

from .models import Collection, CollectionItem
from .queries import (
    add_collection,
    add_collection_item,
    collection_by_id,
    collection_items,
    collections,
    delete_collection,
    delete_collection_item,
    get_or_create_default_collection,
)

__all__ += [
    "Collection", "CollectionItem",
    "add_collection", "add_collection_item", "collection_by_id", "collection_items", "collections",
    "delete_collection", "delete_collection_item", "get_or_create_default_collection",
]

from .queries import collected_sentences, noted_marks, studied_words, word_position

__all__ += ["collected_sentences", "noted_marks", "studied_words", "word_position"]
from .queries import studied_word_ids, vocab_graph_words

__all__ += ["studied_word_ids", "vocab_graph_words"]

from .models import WordRelation
from .queries import replace_word_relations, word_relations

__all__ += ["WordRelation", "replace_word_relations", "word_relations"]

from .models import BookTranslation
from .queries import book_translations, delete_book_translations, save_book_translations

__all__ += ["BookTranslation", "book_translations", "delete_book_translations", "save_book_translations"]
