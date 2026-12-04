/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      // 设计 token —— 与 styles/index.css 的 :root 保持一致（单一事实源）
      // 实测来源：马良浏览器抓取 2026-11-30
      colors: {
        bg: "rgb(250 249 245)",
        // 弹窗/卡片底色。之前模板里一直写 bg-paper，但这个色没注册过 →
        // Tailwind 直接不生成类，弹窗等于没有背景，浮在灰色遮罩上像"白底白字"。
        // 比页面底(250)略亮一档，弹窗才"浮"得起来；不要用纯白，会破坏纸感。
        paper: "rgb(253 252 249)",
        sidebar: "rgb(252 251 247)", // 原键名 left 与内置 text-left/bg-left 撞车，必须改名
        input: "rgb(245 244 239)",
        active: "rgb(220 232 224)",
        "active-row": "rgb(232 242 236)",
        ink: {
          DEFAULT: "rgb(51 52 56)", // 马良主字色
          "2": "rgb(92 93 97)",
          "3": "rgb(122 123 128)",
          "4": "rgb(152 150 143)",
        },
        well: "rgb(245 242 235)",
        line: "rgb(229 226 219)",
        "line-strong": "rgb(211 205 193)",
        accent: "rgb(52 84 71)", // 马良强调绿
        "accent-soft": "rgb(220 232 224)",
        danger: "rgb(164 67 80)", // 马良危险色
      },
      fontSize: {
        // 字号跟视口走（与 styles/index.css 的 --fs-* 同一条曲线）：
        // 1440 保持原几何，1920 起放大，2560 上 chrome 主字号到 14。
        "2xs": ["clamp(11.5px, 0.10vw + 10.14px, 12.5px)", "1.5"],
        xs: ["clamp(12px, 0.13vw + 10.22px, 13.5px)", "1.62"],
        sm: ["clamp(12.5px, 0.15vw + 10.45px, 14px)", "1.66"],
        base: ["clamp(13.5px, 0.16vw + 11.31px, 15px)", "1.7"],
        lg: ["clamp(15px, 0.20vw + 12.27px, 17px)", "1.7"],
        xl: ["clamp(17px, 0.28vw + 13.18px, 21px)", "1.35"],
        "2xl": ["clamp(22px, 0.45vw + 15.85px, 30px)", "1.3"],
        "3xl": ["clamp(26px, 0.60vw + 18.30px, 36px)", "1.22"],
      },
      spacing: {
        topbar: "var(--topbar-h)",
        bottombar: "var(--bottombar-h)",
        leftcol: "var(--left-w)",
      },
      maxWidth: {
        reading: "1500px", // 马良实测 min(1500px, 100%)
      },
      fontFamily: {
        serif: ['"Lora"', '"Noto Serif SC"', '"Songti SC"', "SimSun", "serif"],
      },
    },
  },
  plugins: [],
};

