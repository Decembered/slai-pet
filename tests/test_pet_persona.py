"""SLAI Pet personality addendum is applied without editing local config."""

import unittest

from open_llm_vtuber.pet_persona import apply_slai_pet_persona


class PetPersonaTests(unittest.TestCase):
    def test_xiaoguang_receives_memory_life_and_skill_rules_once(self) -> None:
        prompt = apply_slai_pet_persona("基础人格", "小光", "mao_pro")
        second = apply_slai_pet_persona(prompt, "小光", "mao_pro")

        self.assertIn("save_memory", prompt)
        self.assertIn("自动从对话中提取", prompt)
        self.assertIn("create_writing", prompt)
        self.assertIn("主人难过时先陪伴", prompt)
        self.assertEqual(second.count("SLAI Pet 3.0 人格与真实世界规则"), 1)

    def test_unrelated_character_is_not_modified(self) -> None:
        self.assertEqual(apply_slai_pet_persona("原样", "其他角色", "other"), "原样")


if __name__ == "__main__":
    unittest.main()
