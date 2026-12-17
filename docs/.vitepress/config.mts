import { defineConfig } from 'vitepress'

// Served from https://chrizpro.github.io/blender-chat/ (GitHub Pages project site), hence the base path.
export default defineConfig({
  title: 'Blender Chat',
  description: 'An AI chat panel for Blender that can inspect and edit the open scene.',
  base: '/blender-chat/',
  lang: 'en-US',
  cleanUrls: true,
  lastUpdated: true,

  themeConfig: {
    nav: [
      { text: 'Guide', link: '/guide/what-is-blender-chat' },
      { text: 'Reference', link: '/reference/settings' },
      { text: 'Changelog', link: '/changelog' },
    ],

    sidebar: [
      {
        text: 'Getting started',
        items: [
          { text: 'What is Blender Chat?', link: '/guide/what-is-blender-chat' },
          { text: 'Installation', link: '/guide/installation' },
          { text: 'Connecting a model', link: '/guide/connecting' },
          { text: 'Your first chat', link: '/guide/first-chat' },
        ],
      },
      {
        text: 'Using the panel',
        items: [
          { text: 'The Chat panel', link: '/guide/chat-panel' },
          { text: 'Images and screenshots', link: '/guide/images' },
          { text: 'Sessions and memory', link: '/guide/sessions' },
          { text: 'Tools', link: '/guide/tools' },
          { text: 'Geometry Nodes', link: '/guide/geometry-nodes' },
          { text: 'Usage and cost', link: '/guide/usage' },
          { text: 'Safety', link: '/guide/safety' },
        ],
      },
      {
        text: 'Help',
        items: [
          { text: 'Troubleshooting', link: '/guide/troubleshooting' },
          { text: 'Known limitations', link: '/guide/limitations' },
        ],
      },
      {
        text: 'Reference',
        items: [
          { text: 'Settings', link: '/reference/settings' },
          { text: 'Tool list', link: '/reference/tools' },
          { text: 'Optional MCP server', link: '/reference/mcp-server' },
          { text: 'Privacy and data', link: '/reference/privacy' },
          { text: 'Development and tests', link: '/reference/development' },
        ],
      },
    ],

    socialLinks: [{ icon: 'github', link: 'https://github.com/chrizpro/blender-chat' }],

    editLink: {
      pattern: 'https://github.com/chrizpro/blender-chat/edit/develop/docs/:path',
      text: 'Edit this page on GitHub',
    },

    search: { provider: 'local' },

    footer: {
      message: 'Released under the GPL-3.0-or-later license.',
    },
  },
})
