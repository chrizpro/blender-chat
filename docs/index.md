---
layout: home

hero:
  name: Blender Chat
  text: An AI chat panel inside Blender
  tagline: Ask about your scene or tell it what to build. It reads the scene, runs Python for you, and asks before it changes anything.
  actions:
    - theme: brand
      text: Get started
      link: /guide/what-is-blender-chat
    - theme: alt
      text: Install
      link: /guide/installation
    - theme: alt
      text: GitHub
      link: https://github.com/chrizpro/blender-chat

features:
  - title: Works with your existing login
    details: Uses your installed Codex or Claude CLI and its subscription login. No API key needed; API keys are optional.
  - title: Knows what "it" is
    details: Every message carries a few lines of scene context (mode, active object, selection, recent changes), so "make it red" finds the right object.
  - title: You stay in control
    details: An Approve / Reject card before anything that can modify the scene, and one undo step per script.
  - title: Remembers per .blend
    details: Each saved file keeps its own conversation and project notes. The .blend stores only a random id, so sharing a file never leaks a chat.
  - title: Images in, images out
    details: Attach reference images from a file, the clipboard or a screenshot of Blender, or drag and drop them onto the panel.
  - title: Answers from the manual
    details: Searches Blender's user manual locally and answers how-to questions with the menu path and shortcut first.
---
