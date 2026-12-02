import sys
import logging
from src.orchestrator.chief_of_staff import ChiefOfStaff

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("TestSlackMemory")

def test():
    cos = ChiefOfStaff()
    
    # 1. Record sample messages across multiple channels
    logger.info("Recording test messages across channels...")
    cos.slack_memory.record_message(
        channel_id="C0C0QPK8EQJ",
        channel_name="ai-radar",
        user_id="U12345",
        user_name="Abhishek Pillai",
        text="DeepSeek published a new paper on MLA (Multi-Head Latent Attention) and Triton kernel optimizations.",
        ts="1726000001.000100",
        thread_ts=None,
        is_bot=False
    )
    
    cos.slack_memory.record_message(
        channel_id="C0C0SNPBJ73",
        channel_name="career-outreach",
        user_id="U12345",
        user_name="Abhishek Pillai",
        text="Reached out to Bryan Catanzaro at NVIDIA for an Applied Research Scientist role.",
        ts="1726000002.000200",
        thread_ts=None,
        is_bot=False
    )

    cos.slack_memory.record_message(
        channel_id="C0C0SNS07J5",
        channel_name="academic-copilot",
        user_id="U12345",
        user_name="Abhishek Pillai",
        text="Need to read Howard Schultz Pour Your Heart Into It for Corporate Innovator by tonight.",
        ts="1726000003.000300",
        thread_ts=None,
        is_bot=False
    )

    # 2. Test workspace search
    logger.info("Testing search_workspace for 'Triton'...")
    search_res = cos.slack_memory.search_workspace("Triton")
    assert len(search_res) > 0, "Expected search results for 'Triton'"
    logger.info(f"Search results: {search_res[0]['channel']} -> {search_res[0]['text']}")

    # 3. Test workspace overview query
    logger.info("Testing route_by_intent for 'what's going on on slack'...")
    overview_resp = cos.route_by_intent("what's going on on slack?")
    logger.info("Workspace overview: " + str(overview_resp['text'])[:100])
    assert "ai-radar" in overview_resp["text"].lower() or "slack" in overview_resp["text"].lower()

    # 4. Test channel digest query
    logger.info("Testing route_by_intent for 'what happened in #ai-radar today?'...")
    digest_resp = cos.route_by_intent("what happened in #ai-radar today?")
    logger.info("Channel digest: " + str(digest_resp['text'])[:100])
    assert "ai-radar" in digest_resp["text"].lower()

    # 5. Test search query routing
    logger.info("Testing route_by_intent for 'did anyone mention Triton on slack?'...")
    search_intent_resp = cos.route_by_intent("did anyone mention Triton on slack?")
    logger.info("Search intent result: " + str(search_intent_resp['text'])[:100])
    assert "triton" in search_intent_resp["text"].lower()

    # 6. Test cross-channel context injection
    logger.info("Testing cross-channel context retrieval...")
    cross_ctx = cos.slack_memory.get_cross_channel_context(
        query="Tell me about DeepSeek MLA",
        current_channel="academic-copilot",
        limit=3
    )
    logger.info("Cross-channel context: " + str(cross_ctx)[:100])
    assert "ai-radar" in cross_ctx.lower() or "deepseek" in cross_ctx.lower()

    print("\n✅ ALL SLACK WORKSPACE MEMORY TESTS PASSED!")

if __name__ == '__main__':
    test()
