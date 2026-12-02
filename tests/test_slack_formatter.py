import unittest
from src.gateway.slack_formatter import SlackFormatter


class TestSlackFormatter(unittest.TestCase):
    def test_headers_conversion(self):
        md = "# Heading 1\n## Heading 2\n### Heading 3"
        expected = "*Heading 1*\n*Heading 2*\n*Heading 3*"
        self.assertEqual(SlackFormatter.format_for_slack(md), expected)

    def test_bold_and_italic(self):
        md = "This is **bold** and this is __also bold__."
        expected = "This is *bold* and this is *also bold*."
        self.assertEqual(SlackFormatter.format_for_slack(md), expected)

        md_italic = "This is ***bold and italic*** text."
        expected_italic = "This is *_bold and italic_* text."
        self.assertEqual(SlackFormatter.format_for_slack(md_italic), expected_italic)

    def test_bullets_and_bold(self):
        md = "* **AI Systems Engineer**\n* **LLM Infrastructure Engineer**\n- Regular bullet"
        expected = "• *AI Systems Engineer*\n• *LLM Infrastructure Engineer*\n• Regular bullet"
        self.assertEqual(SlackFormatter.format_for_slack(md), expected)

    def test_horizontal_rules(self):
        md = "Section 1\n***\nSection 2\n---\nSection 3"
        res = SlackFormatter.format_for_slack(md)
        self.assertNotIn("***", res)
        self.assertNotIn("---", res)
        self.assertIn("Section 1", res)
        self.assertIn("Section 2", res)
        self.assertIn("Section 3", res)

    def test_links(self):
        md = "Visit [Argus](https://github.com/argus-ai) for info."
        expected = "Visit <https://github.com/argus-ai|Argus> for info."
        self.assertEqual(SlackFormatter.format_for_slack(md), expected)

    def test_code_blocks_and_inline_code_preserved(self):
        md = (
            "Here is Python code:\n"
            "```python\n"
            "def train(*args, **kwargs):\n"
            "    # This is a comment\n"
            "    power = 2 ** 8\n"
            "    return power\n"
            "```\n"
            "And run `git commit -m \"**message**\"` now."
        )
        res = SlackFormatter.format_for_slack(md)
        self.assertIn("def train(*args, **kwargs):", res)
        self.assertIn("power = 2 ** 8", res)
        self.assertIn("# This is a comment", res)
        self.assertIn("`git commit -m \"**message**\"`", res)

    def test_user_screenshot_exact_sample(self):
        sample = """I am your **Career & Cold Outreach Specialist**, specifically tailored for AI, Systems, and Infrastructure Engineering roles.

My job is to write short, high-converting cold outreach messages to **Engineering Managers, Founders, and Heads of AI Infrastructure** to help you secure interviews for roles like:
* **AI Systems Engineer**
* **LLM Infrastructure Engineer**
* **High-Performance Computing (HPC) Engineer**

### How I help you:
1. **Technical Alignment:** I map your expertise (e.g., kernel optimization, distributed inference, custom KV caching, CUDA/Triton) directly to a target company's performance or infrastructure bottlenecks.
2. **Leader-Friendly Format:** I keep outreach strictly under 110 words—dense with value, zero fluff—so busy engineering leaders actually read it.
3. **Actionable CTAs:** I use low-friction calls to action designed to generate quick replies.
***
**How to use me:**
Just share a link or details about a **target profile, open position, company technical blog/post, or specific infra challenge**, and I'll generate a personalized outreach message ready to send."""

        res = SlackFormatter.format_for_slack(sample)
        # Should not contain any double asterisks
        self.assertNotIn("**", res)
        # Should not contain ###
        self.assertNotIn("###", res)
        # Should not contain ***
        self.assertNotIn("***", res)
        # Should have bullet with bold
        self.assertIn("• *AI Systems Engineer*", res)
        self.assertIn("*How I help you:*", res)
        self.assertIn("1. *Technical Alignment:*", res)
        self.assertIn("*How to use me:*", res)


if __name__ == "__main__":
    unittest.main()
