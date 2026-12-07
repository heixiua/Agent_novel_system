/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      // 设计 token —— 与 styles/index.css 的 :root 保持一致（单一事实源）
      // 色值来自 styles/index.css 的主题变量，改色只改那一处
      // 颜色一律走 CSS 变量，调色时不用逐个组件改字面量
      colors: {
        bg: "rgb(var(--bg) / <alpha-value>)",
        // 弹窗/卡片底色。之前模板里一直写 bg-paper，但这个色没注册过 →
        // Tailwind 直接不生成类，弹窗等于没有背景，浮在灰色遮罩上像"白底白字"。
        paper: "rgb(var(--paper) / <alpha-value>)",
        sidebar: "rgb(var(--bg-sidebar) / <alpha-value>)", // 原键名 left 与内置 text-left/bg-left 撞车，必须改名
        input: "rgb(var(--well) / <alpha-value>)",
        active: "rgb(var(--accent-soft) / <alpha-value>)",
        "active-row": "rgb(var(--accent-row) / <alpha-value>)",
        ink: {
          DEFAULT: "rgb(var(--ink) / <alpha-value>)",
          "2": "rgb(var(--ink-2) / <alpha-value>)",
          "3": "rgb(var(--ink-3) / <alpha-value>)",
          "4": "rgb(var(--ink-4) / <alpha-value>)",
        },
        well: "rgb(var(--well) / <alpha-value>)",
        line: "rgb(var(--line) / <alpha-value>)",
        "line-strong": "rgb(var(--line-strong) / <alpha-value>)",
        accent: "rgb(var(--accent) / <alpha-value>)",
        "accent-soft": "rgb(var(--accent-soft) / <alpha-value>)",
        danger: "rgb(var(--danger) / <alpha-value>)",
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
        reading: "1500px", // 正文行宽上限
      },
      fontFamily: {
        serif: ['"Lora"', '"Noto Serif SC"', '"Songti SC"', "SimSun", "serif"],
      },
    },
  },
  plugins: [],
};

