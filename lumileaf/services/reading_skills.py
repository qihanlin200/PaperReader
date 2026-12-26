"""Resolve opt-in Codex skills at the point of each reading request."""
from lumileaf.research_agent.policy import read_policy, skill_enabled


def enabled_skills(root):
    from lumileaf.research_agent.capabilities import connected_skills, effective, layers, load_profiles

    data = load_profiles(root)
    if not data.get("codex_skills"):
        return {}
    policy = read_policy(root, "")
    scope = layers(data)
    return {key: entry for key, entry in connected_skills(data).items()
            if skill_enabled(policy, key) and effective(entry, scope)["enabled"]}


def reading_prompt(root, identifier, question):
    from lumileaf.research_agent.capabilities import method_profile

    entry = enabled_skills(root).get(identifier)
    if not entry:
        raise ValueError("所选 Codex 技能已停用或断开，请重新选择阅读技能。")
    return method_profile(entry, question).instructions["answer"]
