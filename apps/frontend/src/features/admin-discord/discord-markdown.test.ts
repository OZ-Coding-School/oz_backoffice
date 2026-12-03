import { parseDiscordMessage, parseInline } from "./discord-markdown";

describe("디스코드 마크다운 해석", () => {
  it("글자 꾸밈: 굵게·기울임·밑줄·취소선·스포일러·코드, 겹친 꾸밈", () => {
    expect(parseInline("**굵게** *기울임* __밑줄__ ~~취소~~ ||숨김|| `코드`")).toEqual([
      { t: "strong", c: [{ t: "text", v: "굵게" }] },
      { t: "text", v: " " },
      { t: "em", c: [{ t: "text", v: "기울임" }] },
      { t: "text", v: " " },
      { t: "u", c: [{ t: "text", v: "밑줄" }] },
      { t: "text", v: " " },
      { t: "s", c: [{ t: "text", v: "취소" }] },
      { t: "text", v: " " },
      { t: "spoiler", c: [{ t: "text", v: "숨김" }] },
      { t: "text", v: " " },
      { t: "code", v: "코드" },
    ]);
    expect(parseInline("***둘 다***")).toEqual([{ t: "strong", c: [{ t: "em", c: [{ t: "text", v: "둘 다" }] }] }]);
    expect(parseInline("__**밑줄 굵게**__")).toEqual([
      { t: "u", c: [{ t: "strong", c: [{ t: "text", v: "밑줄 굵게" }] }] },
    ]);
  });

  it("꾸밈이 아닌 것: 단어 속 밑줄, 짝 없는 별표, 역슬래시, 코드 안", () => {
    expect(parseInline("snake_case_name")).toEqual([{ t: "text", v: "snake_case_name" }]);
    expect(parseInline("2 * 3 = 6")).toEqual([{ t: "text", v: "2 * 3 = 6" }]);
    expect(parseInline("\\*별표\\*")).toEqual([{ t: "text", v: "*별표*" }]);
    expect(parseInline("`**그대로**`")).toEqual([{ t: "code", v: "**그대로**" }]);
  });

  it("멘션·링크: 역할·채널·사용자·@everyone, [글자](주소), 주소, 끝 문장부호는 링크 밖", () => {
    expect(parseInline("<@&role:백엔드 12기> <#channel:공지> <@222> @everyone")).toEqual([
      { t: "role", name: "백엔드 12기" },
      { t: "text", v: " " },
      { t: "channel", name: "공지" },
      { t: "text", v: " " },
      { t: "user", id: "222" },
      { t: "text", v: " " },
      { t: "everyone", v: "@everyone" },
    ]);
    expect(parseInline("[설문](https://a.io/x) https://b.io/y.")).toEqual([
      { t: "link", href: "https://a.io/x", c: [{ t: "text", v: "설문" }] },
      { t: "text", v: " " },
      { t: "link", href: "https://b.io/y", c: [{ t: "text", v: "https://b.io/y" }] },
      { t: "text", v: "." },
    ]);
    expect(parseInline("[누르기](javascript:alert(1))")).toEqual([{ t: "text", v: "[누르기](javascript:alert(1))" }]);
  });

  it("블록: 제목·작은 글씨·인용·>>> 인용·코드 블록·목록(중첩·번호)·줄바꿈", () => {
    const blocks = parseDiscordMessage(
      [
        "",
        "# 큰 제목",
        "### 작은 제목",
        "-# 작은 글씨",
        "첫 줄",
        "둘째 줄",
        "> 인용",
        "```js",
        "const a = 1;",
        "```",
        "- 하나",
        "  - 안쪽",
        "- 둘",
        "3. 셋",
        ">>> 끝까지",
        "인용",
      ].join("\n"),
    );
    expect(blocks.map((b) => b.t)).toEqual(["h", "h", "sub", "p", "quote", "codeblock", "list", "list", "quote"]);
    expect(blocks[0]).toEqual({ t: "h", level: 1, c: [{ t: "text", v: "큰 제목" }] });
    expect(blocks[3]).toEqual({ t: "p", c: [{ t: "text", v: "첫 줄" }, { t: "br" }, { t: "text", v: "둘째 줄" }] });
    expect(blocks[5]).toEqual({ t: "codeblock", lang: "js", v: "const a = 1;" });
    expect(blocks[6]).toEqual({
      t: "list",
      ordered: false,
      start: 1,
      items: [
        [
          { t: "p", c: [{ t: "text", v: "하나" }] },
          { t: "list", ordered: false, start: 1, items: [[{ t: "p", c: [{ t: "text", v: "안쪽" }] }]] },
        ],
        [{ t: "p", c: [{ t: "text", v: "둘" }] }],
      ],
    });
    expect(blocks[7]).toMatchObject({ t: "list", ordered: true, start: 3 });
    expect(blocks[8]).toEqual({
      t: "quote",
      c: [{ t: "p", c: [{ t: "text", v: "끝까지" }, { t: "br" }, { t: "text", v: "인용" }] }],
    });
  });

  it("'#제목'(띄어쓰기 없음)·'>인용'은 일반 글자, 닫지 않은 코드 블록도 글자", () => {
    expect(parseDiscordMessage("#태그\n>아님\n```열기만")).toEqual([
      {
        t: "p",
        c: [
          { t: "text", v: "#태그" },
          { t: "br" },
          { t: "text", v: ">아님" },
          { t: "br" },
          { t: "text", v: "```열기만" },
        ],
      },
    ]);
  });
});
