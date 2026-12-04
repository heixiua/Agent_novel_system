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
          "3": "rgb(108 109 114)",
        },
        line: "rgb(229 226 219)",
        accent: "rgb(52 84 71)", // 马良强调绿
        danger: "rgb(164 67 80)", // 马良危险色
      },
      fontSize: {
        "2xs": ["11px", "1.5"],
        xs: ["12px", "1.6"],
        sm: ["13px", "1.6"],
        base: ["15px", "1.7"],
        lg: ["16px", "1.9"],
        xl: ["24px", "1.35"],
      },
      spacing: {
        topbar: "56px",
        bottombar: "32px",
        leftcol: "320px",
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

