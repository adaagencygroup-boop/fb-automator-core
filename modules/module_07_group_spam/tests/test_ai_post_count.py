"""Module 7 post generation supports twenty results without changing comment limits."""

import unittest

from pydantic import ValidationError

from modules.module_07_group_spam.app.schemas.request import GenerateCommentsInput, GeneratePostsInput
from modules.module_07_group_spam.app.services.ai_service import generate_posts


class AIPostCountTests(unittest.TestCase):
    def test_post_and_comment_limits_match_at_twenty(self):
        common = {"model": "gpt-4o", "prompt": "Nội dung mẫu"}
        self.assertEqual(GeneratePostsInput(**common, count=20).count, 20)
        self.assertEqual(GenerateCommentsInput(**common, count=20).count, 20)
        with self.assertRaises(ValidationError):
            GeneratePostsInput(**common, count=21)
        with self.assertRaises(ValidationError):
            GenerateCommentsInput(**common, count=21)

    def test_twenty_posts_are_generated_in_small_batches(self):
        calls = []

        def caller(_model, _key, prompt):
            calls.append(prompt)
            amount = 2 if "đúng 2 bài đăng" in prompt else 3
            return "===BAI_DANG_MOI===".join(f"Bài {index}" for index in range(1, amount + 1))

        posts = generate_posts("gpt-4o", "test-key", "Nội dung mẫu", 20, caller=caller)

        self.assertEqual(len(calls), 7)
        self.assertEqual(sum("đúng 3 bài đăng" in prompt for prompt in calls), 6)
        self.assertEqual(sum("đúng 2 bài đăng" in prompt for prompt in calls), 1)
        self.assertEqual(len(posts), 20)
        self.assertEqual(posts[0], "Bài 1")
        self.assertEqual(posts[-1], "Bài 2")

    def test_twenty_comments_are_generated_in_two_batches(self):
        calls = []

        def caller(_model, _key, prompt):
            calls.append(prompt)
            return "===BAI_DANG_MOI===".join(f"Bình luận {index}" for index in range(1, 11))

        comments = generate_posts("gpt-4o", "test-key", "Nội dung mẫu", 20, comment=True, caller=caller)

        self.assertEqual(len(calls), 2)
        self.assertEqual(len(comments), 20)
        self.assertEqual(comments[0], "Bình luận 1")
        self.assertEqual(comments[-1], "Bình luận 10")


if __name__ == "__main__":
    unittest.main()
