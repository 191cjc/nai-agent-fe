import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { observer } from 'mobx-react-lite'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { TransformControls } from 'three/examples/jsm/controls/TransformControls.js'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { VRMLoaderPlugin, type VRM, type VRMHumanBoneName } from '@pixiv/three-vrm'
import {
  Download, Eye, EyeOff, FlipHorizontal2, ImageUp, Move, RotateCcw, RotateCw, Upload,
} from 'lucide-react'
import mannequinUrl from './assets/anime-mannequin.vrm?url'
import { webPath } from './api'
import {
  ANIMA_3DPOSE_OUTLINE, BONE_GROUPS, EDITABLE_BONES, QUICK_CAMERAS,
  defaultPose3D, defaultPose3DState, degToRad, radToDeg,
  type BoneDef, type ScenePose3DBody, type ScenePose3DState, type Vec3,
} from './pose3d'
import type { SceneStore } from './scene-store'

type Selection = { kind: 'bone'; name: string } | { kind: 'root'; mode: 'translate' | 'rotate' } | null

interface OutlineEntry {
  mesh: THREE.Mesh | THREE.SkinnedMesh
  material: THREE.ShaderMaterial
}

interface BodySculptData {
  geometry: THREE.BufferGeometry
  basePositions: Float32Array
  signZ: number
  chestY: number
  spineY: number
  hipsY: number
}

interface EngineState {
  renderer: THREE.WebGLRenderer
  scene: THREE.Scene
  camera: THREE.PerspectiveCamera
  orbit: OrbitControls
  transform: TransformControls
  gizmoHelper: THREE.Object3D
  floorGrid: THREE.GridHelper
  markersGroup: THREE.Group
  markers: Map<string, THREE.Mesh>
  vrm: VRM | null
  bodyRoot: THREE.Group | null
  solidMat: THREE.MeshPhysicalMaterial | null
  outlines: OutlineEntry[]
  sculpt: BodySculptData | null
  baseFeetOffset: number
  draggingGizmo: boolean
  draggingOrbit: boolean
  readyResolve: (() => void) | null
  readyPromise: Promise<void>
  disposed: boolean
}

function clamp01(x: number): number { return x < 0 ? 0 : (x > 1 ? 1 : x) }
function smoothstep(e0: number, e1: number, x: number): number {
  if (e1 === e0) return x < e0 ? 0 : 1
  const t = clamp01((x - e0) / (e1 - e0))
  return t * t * (3 - 2 * t)
}

function bodyOutlineColor(color: THREE.Color): THREE.Color {
  const hsl = { h: 0, s: 0, l: 0 }
  color.getHSL(hsl, THREE.SRGBColorSpace)
  if (hsl.s < 0.08) return new THREE.Color(hsl.l > 0.5 ? '#ff00cc' : '#00ffff')
  return new THREE.Color().setHSL((hsl.h + 0.5) % 1, 1, 0.5, THREE.SRGBColorSpace)
}

function attachOutlines(bodyRoot: THREE.Object3D, colorHex: string, width: number, height: number): OutlineEntry[] {
  const col = bodyOutlineColor(new THREE.Color(colorHex))
  const entries: OutlineEntry[] = []
  const sources: (THREE.Mesh | THREE.SkinnedMesh)[] = []
  bodyRoot.traverse(src => {
    if (src instanceof THREE.Mesh && src.visible && src.geometry?.attributes.normal) {
      sources.push(src)
    }
  })
  for (const src of sources) {
    const mat = new THREE.ShaderMaterial({
      side: THREE.BackSide,
      toneMapped: false,
      uniforms: {
        outlineColor: { value: col.clone() },
        resolution: { value: new THREE.Vector2(Math.max(1, width), Math.max(1, height)) },
        thickness: { value: 4.0 },
      },
      vertexShader: `
        #include <common>
        #include <skinning_pars_vertex>
        uniform vec2 resolution;
        uniform float thickness;
        void main() {
          #include <skinbase_vertex>
          #include <beginnormal_vertex>
          #include <skinnormal_vertex>
          vec3 outlineNormal = normalize(normalMatrix * objectNormal);
          #include <begin_vertex>
          #include <skinning_vertex>
          #include <project_vertex>
          vec2 dir = (projectionMatrix * vec4(outlineNormal, 0.0)).xy * resolution;
          dir /= max(length(dir), 0.00001);
          gl_Position.xy += dir * (2.0 * thickness / resolution) * gl_Position.w;
        }`,
      fragmentShader: `
        uniform vec3 outlineColor;
        void main() {
          gl_FragColor = vec4(outlineColor, 1.0);
          #include <colorspace_fragment>
        }`,
    })
    let m: THREE.Mesh | THREE.SkinnedMesh
    if (src instanceof THREE.SkinnedMesh) {
      const sk = new THREE.SkinnedMesh(src.geometry, mat)
      sk.bindMode = src.bindMode
      sk.bind(src.skeleton, src.bindMatrix)
      sk.bindMatrixInverse.copy(src.bindMatrixInverse)
      m = sk
    } else {
      m = new THREE.Mesh(src.geometry, mat)
    }
    m.renderOrder = -1
    m.frustumCulled = false
    src.parent?.add(m)
    entries.push({ mesh: m, material: mat })
  }
  return entries
}

function applyBodySculpt(sculpt: BodySculptData, body: ScenePose3DBody): void {
  const pos = sculpt.geometry.attributes.position as THREE.BufferAttribute
  const arr = pos.array as Float32Array
  arr.set(sculpt.basePositions)

  const bustForward = body.bust
  const bustSide = bustForward > 0 ? bustForward * 0.27 : bustForward * 0.25
  const bustDrop = bustForward > 0 ? -bustForward * 0.25 : -bustForward * 0.25
  const waistSlim = body.waist
  const hipCurve = body.hip

  if (bustForward !== 0 || waistSlim !== 1 || hipCurve !== 1) {
    const bustY = sculpt.chestY + 0.015
    const waistY = (sculpt.spineY + sculpt.hipsY) * 0.5 + 0.04
    const hipY = sculpt.hipsY - 0.02
    const signZ = sculpt.signZ
    for (let i = 0; i < pos.count; i++) {
      let x = arr[3 * i]
      let y = arr[3 * i + 1]
      let z = arr[3 * i + 2]
      const zf = z * signZ
      const torsoX = 1.0 - smoothstep(0.125, 0.165, Math.abs(x))
      if (torsoX > 0) {
        if (bustForward !== 0 && y > bustY - 0.13 && y < bustY + 0.14 && zf > 0.018) {
          const zMask = smoothstep(0.018, 0.072, zf)
          const sgn = x >= 0 ? 1 : -1
          const dx = Math.abs(x) - 0.062
          const dy = y - bustY
          const ry = dy >= 0 ? 0.106 : 0.080
          const rx = 0.090
          const r2 = (dx / rx) ** 2 + (dy / ry) ** 2
          if (r2 < 1.0) {
            const u = 1.0 - r2
            const t = Math.pow(u * u * (3 - 2 * u), 0.68)
            const cleav = 0.24 + 0.76 * smoothstep(0.0, 0.024, Math.abs(x))
            const m = torsoX * zMask * t * cleav
            const lowerFull = 1.0 + 0.20 * smoothstep(0.015, -0.040, dy)
            z += signZ * bustForward * m * lowerFull
            const lowerBias = smoothstep(0.035, -0.045, dy)
            y += bustDrop * m * (0.25 + 0.75 * lowerBias)
            const sideBias = smoothstep(-0.02, 0.04, dx)
            x += sgn * bustSide * m * sideBias
          }
        }
        if (waistSlim !== 1.0 && y > waistY - 0.12 && y < waistY + 0.12) {
          const wy = Math.exp(-(((y - waistY) / 0.068) ** 2))
          x *= 1.0 + (waistSlim - 1.0) * torsoX * wy
        }
        if (hipCurve !== 1.0 && y > hipY - 0.12 && y < hipY + 0.10) {
          const hy = Math.exp(-(((y - hipY) / 0.065) ** 2))
          x *= 1.0 + (hipCurve - 1.0) * torsoX * hy
        }
      }
      arr[3 * i] = x
      arr[3 * i + 1] = y
      arr[3 * i + 2] = z
    }
  }
  pos.needsUpdate = true
  sculpt.geometry.computeVertexNormals()
}

function fitImageToBlackCanvas(file: File, width: number, height: number): Promise<Blob> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => {
      URL.revokeObjectURL(url)
      const canvas = document.createElement('canvas')
      canvas.width = width
      canvas.height = height
      const ctx = canvas.getContext('2d')
      if (!ctx) { reject(new Error('无法创建画布上下文')); return }
      ctx.fillStyle = '#000000'
      ctx.fillRect(0, 0, width, height)
      const scale = Math.min(width / img.naturalWidth, height / img.naturalHeight)
      const dw = Math.round(img.naturalWidth * scale)
      const dh = Math.round(img.naturalHeight * scale)
      ctx.drawImage(img, Math.round((width - dw) / 2), Math.round((height - dh) / 2), dw, dh)
      canvas.toBlob(blob => {
        if (blob) resolve(blob)
        else reject(new Error('PNG 导出失败'))
      }, 'image/png')
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('无法读取上传的图片'))
    }
    img.src = url
  })
}

const r4 = (v: number) => Math.round(v * 10000) / 10000

export const Pose3DEditor = observer(({ scene }: { scene: SceneStore }) => {
  const stageRef = useRef<HTMLDivElement>(null)
  const engineRef = useRef<EngineState | null>(null)
  const sceneRef = useRef(scene)
  sceneRef.current = scene

  const [loading, setLoading] = useState(true)
  const [webglError, setWebglError] = useState('')
  const [selection, setSelection] = useState<Selection>(null)
  const [boneGroup, setBoneGroup] = useState<BoneDef['group']>('leftArm')
  const [showMarkers, setShowMarkers] = useState(true)
  const [showGrid, setShowGrid] = useState(true)
  const [useRunPoseFallback, setUseRunPoseFallback] = useState(false)
  const selectionRef = useRef<Selection>(null)
  selectionRef.current = selection
  const showMarkersRef = useRef(showMarkers)
  showMarkersRef.current = showMarkers
  const showGridRef = useRef(showGrid)
  showGridRef.current = showGrid

  const jsonInputRef = useRef<HTMLInputElement>(null)
  const pngInputRef = useRef<HTMLInputElement>(null)

  const { w, h } = scene.draft.canvas
  const pose3d = scene.draft.pose3d ?? defaultPose3D(true)
  const state: ScenePose3DState = pose3d.state ?? defaultPose3DState()
  const isUpload = state.source === 'upload'
  const uploadPreviewUrl = (!useRunPoseFallback && pose3d.render_id)
    ? webPath(`/api/comfy/pose-renders/${pose3d.render_id}/image`)
    : (pose3d.source_run_id ? webPath(`/api/comfy/runs/${pose3d.source_run_id}/pose-image`) : null)
  const showOutline = pose3d.model === ANIMA_3DPOSE_OUTLINE

  // Keep a ref to latest model outline flag for offscreen render
  const showOutlineRef = useRef(showOutline)
  showOutlineRef.current = showOutline

  // Initialize Three.js WebGL scene once while in editor source mode
  useEffect(() => {
    if (isUpload) {
      sceneRef.current.setPose3DRenderer(null)
      return
    }
    const container = stageRef.current
    if (!container) return

    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, alpha: false })
    } catch {
      setWebglError('当前浏览器环境不支持 WebGL，可直接上传外部渲染好的黑底 3D 姿势 PNG。')
      setLoading(false)
      return
    }
    setWebglError('')
    setLoading(true)

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
    renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    const initW = Math.max(200, container.clientWidth || 480)
    const initH = Math.max(200, container.clientHeight || 480)
    renderer.setSize(initW, initH, false)
    renderer.domElement.className = 'pose3d-webgl'
    container.innerHTML = ''
    container.appendChild(renderer.domElement)

    const threeScene = new THREE.Scene()
    threeScene.background = new THREE.Color('#000000')
    threeScene.add(new THREE.HemisphereLight(0xc9dcff, 0x253044, 1.7))
    const keyLight = new THREE.DirectionalLight(0xffffff, 3.2)
    keyLight.position.set(-2, 4, 3)
    keyLight.target.position.set(0, 0.9, 0)
    threeScene.add(keyLight, keyLight.target)
    const rimLight = new THREE.DirectionalLight(0x87aaff, 2.0)
    rimLight.position.set(2, 2, -3)
    threeScene.add(rimLight)

    const floorGrid = new THREE.GridHelper(3.2, 16, 0x3b4456, 0x1e2430)
    floorGrid.visible = showGridRef.current
    threeScene.add(floorGrid)

    const camera = new THREE.PerspectiveCamera(36, initW / initH, 0.05, 100)
    camera.position.set(0, 0.92, 2.85)

    const orbit = new OrbitControls(camera, renderer.domElement)
    orbit.enableDamping = true
    orbit.dampingFactor = 0.08
    orbit.minDistance = 0.55
    orbit.maxDistance = 8.0
    orbit.target.set(0, 0.86, 0)
    orbit.update()

    const transform = new TransformControls(camera, renderer.domElement)
    transform.setSize(0.75)
    transform.setSpace('local')
    const gizmoHelper = transform.getHelper()
    threeScene.add(gizmoHelper)

    const markersGroup = new THREE.Group()
    markersGroup.visible = showMarkersRef.current
    const markers = new Map<string, THREE.Mesh>()
    const markerGeo = new THREE.SphereGeometry(0.022, 12, 10)
    for (const def of EDITABLE_BONES) {
      const mat = new THREE.MeshBasicMaterial({
        color: 0xf5c26b,
        transparent: true,
        opacity: 0.72,
        depthTest: false,
      })
      const sphere = new THREE.Mesh(markerGeo, mat)
      sphere.userData = { boneName: def.name }
      sphere.renderOrder = 20
      markersGroup.add(sphere)
      markers.set(def.name, sphere)
    }
    threeScene.add(markersGroup)

    let readyResolve: (() => void) | null = null
    const readyPromise = new Promise<void>(resolve => { readyResolve = resolve })

    const engine: EngineState = {
      renderer, scene: threeScene, camera, orbit, transform, gizmoHelper, floorGrid,
      markersGroup, markers, vrm: null, bodyRoot: null, solidMat: null, outlines: [],
      sculpt: null, baseFeetOffset: 0, draggingGizmo: false, draggingOrbit: false,
      readyResolve, readyPromise, disposed: false,
    }
    engineRef.current = engine

    // Sync OrbitControls end -> MobX state
    const onOrbitStart = () => { engine.draggingOrbit = true }
    const onOrbitEnd = () => {
      engine.draggingOrbit = false
      if (engine.draggingGizmo || engine.disposed) return
      const p = camera.position
      const t = orbit.target
      sceneRef.current.updatePose3DState(s => {
        s.camera = {
          position: [r4(p.x), r4(p.y), r4(p.z)],
          target: [r4(t.x), r4(t.y), r4(t.z)],
          fov: r4(camera.fov),
        }
      }, 'pose3d-camera')
    }
    orbit.addEventListener('start', onOrbitStart)
    orbit.addEventListener('end', onOrbitEnd)

    // Sync TransformControls drag -> VRM update & commit on release
    const onDraggingChanged = (event: { value: unknown }) => {
      const active = Boolean(event.value)
      engine.draggingGizmo = active
      orbit.enabled = !active
      if (!active && !engine.disposed) {
        const sel = selectionRef.current
        if (sel?.kind === 'bone' && engine.vrm) {
          const node = engine.vrm.humanoid.getNormalizedBoneNode(sel.name as VRMHumanBoneName)
          if (node) {
            const rot: Vec3 = [r4(node.rotation.x), r4(node.rotation.y), r4(node.rotation.z)]
            sceneRef.current.updatePose3DState(s => {
              s.bones = { ...s.bones, [sel.name]: rot }
              s.preset_key = null
            }, `pose3d-bone-${sel.name}`)
          }
        } else if (sel?.kind === 'root' && engine.bodyRoot) {
          const p = engine.bodyRoot.position
          const r = engine.bodyRoot.rotation
          const yOff = engine.baseFeetOffset * engine.bodyRoot.scale.y
          sceneRef.current.updatePose3DState(s => {
            s.root_position = [r4(p.x), r4(p.y - yOff), r4(p.z)]
            s.root_rotation = [r4(r.x), r4(r.y), r4(r.z)]
            s.preset_key = null
          }, 'pose3d-root')
        }
      }
    }
    const onTransformChange = () => {
      if (engine.vrm && engine.draggingGizmo) {
        engine.vrm.update(0)
      }
    }
    transform.addEventListener('dragging-changed', onDraggingChanged)
    transform.addEventListener('objectChange', onTransformChange)

    // Raycast click on joint markers to select a bone
    const raycaster = new THREE.Raycaster()
    const pointerDown = { x: 0, y: 0 }
    const onPointerDown = (e: PointerEvent) => { pointerDown.x = e.clientX; pointerDown.y = e.clientY }
    const onPointerUp = (e: PointerEvent) => {
      if (!showMarkersRef.current || engine.draggingGizmo) return
      if (Math.hypot(e.clientX - pointerDown.x, e.clientY - pointerDown.y) > 5) return
      const rect = renderer.domElement.getBoundingClientRect()
      if (!rect.width || !rect.height) return
      const ndc = new THREE.Vector2(
        ((e.clientX - rect.left) / rect.width) * 2 - 1,
        -((e.clientY - rect.top) / rect.height) * 2 + 1,
      )
      raycaster.setFromCamera(ndc, camera)
      const hits = raycaster.intersectObjects([...markers.values()], false)
      if (hits.length > 0) {
        const boneName = hits[0].object.userData?.boneName as string | undefined
        if (boneName) {
          setSelection({ kind: 'bone', name: boneName })
          const def = EDITABLE_BONES.find(item => item.name === boneName)
          if (def) setBoneGroup(def.group)
        }
      }
    }
    renderer.domElement.addEventListener('pointerdown', onPointerDown)
    renderer.domElement.addEventListener('pointerup', onPointerUp)

    // Load stripped CC0 VRM mannequin
    const loader = new GLTFLoader()
    loader.register(parser => new VRMLoaderPlugin(parser))
    loader.loadAsync(mannequinUrl).then(gltf => {
      if (engine.disposed) return
      const vrm = gltf.userData.vrm as VRM | undefined
      if (!vrm) {
        setWebglError('3D 素体模型解析失败。')
        setLoading(false)
        return
      }
      const isVrm0 = vrm.meta?.metaVersion === '0'
      if (isVrm0) vrm.scene.rotation.y = Math.PI
      vrm.scene.updateMatrixWorld(true)

      const curState = sceneRef.current.draft.pose3d?.state ?? defaultPose3DState()
      const solidMat = new THREE.MeshPhysicalMaterial({
        side: THREE.DoubleSide,
        color: new THREE.Color(curState.body.color),
        roughness: 0.38,
        metalness: 0.04,
        clearcoat: 0.2,
        clearcoatRoughness: 0.38,
      })

      const rawChest = vrm.humanoid.getRawBoneNode('upperChest') ?? vrm.humanoid.getRawBoneNode('chest')
      const rawSpine = vrm.humanoid.getRawBoneNode('spine')
      const rawHips = vrm.humanoid.getRawBoneNode('hips')
      const chestY = rawChest ? rawChest.getWorldPosition(new THREE.Vector3()).y : 1.15
      const spineY = rawSpine ? rawSpine.getWorldPosition(new THREE.Vector3()).y : 0.98
      const hipsY = rawHips ? rawHips.getWorldPosition(new THREE.Vector3()).y : 0.85

      let sculpt: BodySculptData | null = null
      vrm.scene.traverse(obj => {
        if (!(obj instanceof THREE.Mesh)) return
        const matName = (Array.isArray(obj.material) ? obj.material[0]?.name : obj.material?.name) || obj.name || ''
        obj.geometry = obj.geometry.clone()
        obj.material = solidMat
        obj.frustumCulled = false
        if (/body_00_skin/i.test(matName) && obj.geometry.attributes.position) {
          const arr = obj.geometry.attributes.position.array as Float32Array
          sculpt = {
            geometry: obj.geometry,
            basePositions: new Float32Array(arr),
            signZ: isVrm0 ? -1 : 1,
            chestY, spineY, hipsY,
          }
        }
      })

      const bodyRoot = new THREE.Group()
      bodyRoot.add(vrm.scene)
      bodyRoot.updateMatrixWorld(true)
      const restBox = new THREE.Box3().setFromObject(bodyRoot)
      engine.baseFeetOffset = -restBox.min.y

      const cw = renderer.domElement.width
      const ch = renderer.domElement.height
      const outlines = attachOutlines(bodyRoot, curState.body.color, cw, ch)
      threeScene.add(bodyRoot)

      engine.vrm = vrm
      engine.bodyRoot = bodyRoot
      engine.solidMat = solidMat
      engine.outlines = outlines
      engine.sculpt = sculpt

      // Apply initial state immediately
      syncStateToEngine(engine, curState, showOutlineRef.current, true)
      setLoading(false)
      engine.readyResolve?.()
      engine.readyResolve = null
    }).catch(() => {
      if (!engine.disposed) {
        setWebglError('3D 素体模型加载失败，请刷新重试或直接上传外部 3D 素体图。')
        setLoading(false)
      }
    })

    // Register exact-resolution offscreen PNG renderer on SceneStore
    sceneRef.current.setPose3DRenderer(async (targetW: number, targetH: number): Promise<Blob> => {
      await engine.readyPromise
      if (engine.disposed || !engine.vrm) throw new Error('3D 编辑器尚未就绪')
      const curState = sceneRef.current.draft.pose3d?.state ?? defaultPose3DState()
      const useOutline = (sceneRef.current.draft.pose3d?.model ?? ANIMA_3DPOSE_OUTLINE) === ANIMA_3DPOSE_OUTLINE

      const prevSize = renderer.getSize(new THREE.Vector2())
      const prevDpr = renderer.getPixelRatio()
      const prevAspect = camera.aspect
      const prevGizmo = gizmoHelper.visible
      const prevMarkers = markersGroup.visible
      const prevGrid = floorGrid.visible

      try {
        gizmoHelper.visible = false
        markersGroup.visible = false
        floorGrid.visible = false

        syncStateToEngine(engine, curState, useOutline, true)
        renderer.setPixelRatio(1)
        renderer.setSize(targetW, targetH, false)
        camera.aspect = targetW / targetH
        camera.fov = curState.camera.fov
        camera.updateProjectionMatrix()
        for (const entry of engine.outlines) {
          entry.mesh.visible = useOutline
          entry.material.uniforms.resolution.value.set(targetW, targetH)
          entry.material.uniforms.thickness.value = useOutline ? 4.0 : 0.0
        }
        engine.vrm.update(0)
        threeScene.updateMatrixWorld(true)
        renderer.render(threeScene, camera)

        const blob = await new Promise<Blob | null>(resolve => renderer.domElement.toBlob(resolve, 'image/png'))
        if (!blob) throw new Error('3D 姿势 PNG 导出失败')
        return blob
      } finally {
        gizmoHelper.visible = prevGizmo
        markersGroup.visible = prevMarkers
        floorGrid.visible = prevGrid
        renderer.setPixelRatio(prevDpr)
        renderer.setSize(prevSize.x, prevSize.y, false)
        camera.aspect = prevAspect
        camera.updateProjectionMatrix()
        const rw = Math.max(1, prevSize.x)
        const rh = Math.max(1, prevSize.y)
        for (const entry of engine.outlines) {
          entry.mesh.visible = showOutlineRef.current
          entry.material.uniforms.resolution.value.set(rw, rh)
          entry.material.uniforms.thickness.value = showOutlineRef.current ? 4.0 : 0.0
        }
        renderer.render(threeScene, camera)
      }
    })

    // Resize observer keeps preview crisp and aspect-locked to container
    const resizeObserver = new ResizeObserver(([{ contentRect: { width, height } }]) => {
      if (engine.disposed || width < 32 || height < 32) return
      const rw = Math.round(width)
      const rh = Math.round(height)
      renderer.setSize(rw, rh, false)
      camera.aspect = rw / rh
      camera.updateProjectionMatrix()
      for (const entry of engine.outlines) {
        entry.material.uniforms.resolution.value.set(rw, rh)
      }
    })
    resizeObserver.observe(container)

    // Render loop updates orbit damping and keeps joint spheres pinned to world bone positions
    let raf = 0
    const tmpPos = new THREE.Vector3()
    const tick = () => {
      if (engine.disposed) return
      raf = requestAnimationFrame(tick)
      orbit.update()
      if (engine.vrm && markersGroup.visible) {
        engine.vrm.scene.updateMatrixWorld(true)
        const selBone = selectionRef.current?.kind === 'bone' ? selectionRef.current.name : null
        for (const [name, sphere] of markers) {
          const raw = engine.vrm.humanoid.getRawBoneNode(name as VRMHumanBoneName)
          if (raw) {
            raw.getWorldPosition(tmpPos)
            sphere.position.copy(tmpPos)
            const mat = sphere.material as THREE.MeshBasicMaterial
            const isSel = selBone === name
            mat.color.setHex(isSel ? 0x38bdf8 : 0xf5c26b)
            mat.opacity = isSel ? 0.98 : 0.62
            sphere.scale.setScalar(isSel ? 1.45 : 1.0)
          }
        }
      }
      renderer.render(threeScene, camera)
    }
    raf = requestAnimationFrame(tick)

    return () => {
      engine.disposed = true
      cancelAnimationFrame(raf)
      resizeObserver.disconnect()
      sceneRef.current.setPose3DRenderer(null)
      orbit.removeEventListener('start', onOrbitStart)
      orbit.removeEventListener('end', onOrbitEnd)
      transform.removeEventListener('dragging-changed', onDraggingChanged)
      transform.removeEventListener('objectChange', onTransformChange)
      renderer.domElement.removeEventListener('pointerdown', onPointerDown)
      renderer.domElement.removeEventListener('pointerup', onPointerUp)
      transform.detach()
      transform.dispose()
      orbit.dispose()
      markerGeo.dispose()
      for (const sphere of markers.values()) (sphere.material as THREE.Material).dispose()
      for (const entry of engine.outlines) {
        entry.mesh.removeFromParent()
        entry.material.dispose()
      }
      engine.solidMat?.dispose()
      floorGrid.geometry.dispose()
      renderer.dispose()
      engineRef.current = null
    }
  }, [isUpload])

  // Sync MobX pose3d state -> Three.js whenever state/model changes
  const stateJson = JSON.stringify(state)
  useEffect(() => {
    const engine = engineRef.current
    if (!engine || !engine.vrm || engine.draggingGizmo) return
    syncStateToEngine(engine, state, showOutline, !engine.draggingOrbit)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stateJson, showOutline])

  // Sync selection -> TransformControls attachment
  useEffect(() => {
    const engine = engineRef.current
    if (!engine || !engine.vrm || !engine.bodyRoot) return
    if (!selection) {
      engine.transform.detach()
      return
    }
    if (selection.kind === 'bone') {
      const node = engine.vrm.humanoid.getNormalizedBoneNode(selection.name as VRMHumanBoneName)
      if (node) {
        engine.transform.setMode('rotate')
        engine.transform.setSpace('local')
        engine.transform.attach(node)
      }
    } else {
      engine.transform.setMode(selection.mode)
      engine.transform.setSpace('world')
      engine.transform.attach(engine.bodyRoot)
    }
  }, [selection, loading])

  useEffect(() => { setUseRunPoseFallback(false) }, [pose3d.render_id, pose3d.source_run_id])

  // Sync helper visibility toggles
  useEffect(() => {
    const engine = engineRef.current
    if (!engine) return
    engine.markersGroup.visible = showMarkers
    engine.floorGrid.visible = showGrid
  }, [showMarkers, showGrid])

  const selectedBoneDef = selection?.kind === 'bone'
    ? EDITABLE_BONES.find(item => item.name === selection.name) ?? null : null
  const selectedBoneRot: Vec3 = selection?.kind === 'bone'
    ? (state.bones[selection.name] ?? [0, 0, 0]) : [0, 0, 0]

  const setSelectedBoneAxis = (axis: 0 | 1 | 2, deg: number) => {
    if (selection?.kind !== 'bone') return
    const name = selection.name
    scene.updatePose3DState(s => {
      const cur: Vec3 = s.bones[name] ? [...s.bones[name]] : [0, 0, 0]
      cur[axis] = degToRad(deg)
      s.bones = { ...s.bones, [name]: cur }
      s.preset_key = null
    }, `pose3d-slider-${name}-${axis}`)
  }

  const resetSelectedBone = () => {
    if (selection?.kind !== 'bone') return
    const name = selection.name
    scene.updatePose3DState(s => {
      const next = { ...s.bones }
      delete next[name]
      s.bones = next
      s.preset_key = null
    })
  }

  const onExportJson = () => {
    const blob = new Blob([JSON.stringify(state, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `pose3d-${state.preset_key || 'custom'}.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  const onImportJson = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    const text = await file.text()
    scene.importPose3DJson(text)
  }

  const onUploadExternalPng = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    try {
      const fitted = await fitImageToBlackCanvas(file, w, h)
      await scene.uploadExternalPose3D(fitted)
    } catch (err) {
      scene.error = err instanceof Error ? err.message : '外部 3D 姿势图处理失败。'
    }
  }

  return (
    <div className="pose3d-editor">
      <div className="pose3d-bar" role="toolbar" aria-label="3D 姿势快捷工具">
        <div className="pose3d-cam-group">
          {QUICK_CAMERAS.map(item => (
            <button key={item.key} type="button" className="text-action" disabled={isUpload}
              onClick={() => scene.updatePose3DState(s => { s.camera = { ...item.camera } })}>
              {item.label}
            </button>
          ))}
        </div>
        <div className="pose3d-actions">
          <button type="button" className="text-action" disabled={isUpload} title="左右镜像当前姿势与视角"
            onClick={() => scene.mirrorPose3D()}><FlipHorizontal2 size={14} aria-hidden="true" /> 镜像</button>
          <button type="button" className="text-action" disabled={isUpload} title="重置为自然站姿"
            onClick={() => { setSelection(null); scene.resetPose3D() }}><RotateCcw size={14} aria-hidden="true" /> 重置</button>
          <button type="button" className={`text-action${showMarkers ? ' active' : ''}`} disabled={isUpload}
            title="切换显示关节点（导出时自动隐藏）" onClick={() => setShowMarkers(v => !v)}>
            {showMarkers ? <Eye size={14} aria-hidden="true" /> : <EyeOff size={14} aria-hidden="true" />} 关节点
          </button>
          <button type="button" className={`text-action${showGrid ? ' active' : ''}`} disabled={isUpload}
            title="切换参考地网（导出时自动隐藏）" onClick={() => setShowGrid(v => !v)}>地网</button>
        </div>
      </div>

      <div className="pose3d-stage-shell">
        <div className="pose3d-stage" style={{ aspectRatio: `${w} / ${h}` }}>
          {isUpload && uploadPreviewUrl ? (
            <div className="pose3d-upload-preview">
              <img src={uploadPreviewUrl} alt="外部 3D 姿势图"
                onError={() => { if (!useRunPoseFallback && pose3d.source_run_id) setUseRunPoseFallback(true) }} />
              <div className="pose3d-upload-banner">
                <span>使用外部上传的 3D 姿势图（{w}×{h}）</span>
                <button type="button" className="secondary" onClick={() => pngInputRef.current?.click()}>重新上传</button>
                <button type="button" className="primary" onClick={() => scene.updatePose3DState(s => { s.source = 'editor' })}>切回 3D 编辑器</button>
              </div>
            </div>
          ) : (
            <>
              <div ref={stageRef} className="pose3d-canvas-host" />
              <div className="pose3d-hud" aria-hidden="true">
                <span>{w}×{h}</span>
                <span>{showOutline ? '4px 轮廓' : '无轮廓'}</span>
                <span>FOV {Math.round(state.camera.fov)}°</span>
              </div>
              {loading && <div className="pose3d-overlay">正在加载二次元 3D 素体…</div>}
              {webglError && <div className="pose3d-overlay error">{webglError}</div>}
            </>
          )}
        </div>
      </div>

      {!isUpload && (
        <div className="pose3d-bones-panel">
          <div className="pose3d-bone-tabs" role="tablist" aria-label="骨骼部位分组">
            {BONE_GROUPS.map(g => (
              <button key={g.key} type="button" role="tab" aria-selected={boneGroup === g.key}
                className={boneGroup === g.key ? 'active' : ''} onClick={() => setBoneGroup(g.key)}>{g.label}</button>
            ))}
            <button type="button"
              className={selection?.kind === 'root' && selection.mode === 'translate' ? 'active' : ''}
              onClick={() => setSelection(sel => sel?.kind === 'root' && sel.mode === 'translate' ? null : { kind: 'root', mode: 'translate' })}>
              <Move size={12} aria-hidden="true" /> 整体位移
            </button>
            <button type="button"
              className={selection?.kind === 'root' && selection.mode === 'rotate' ? 'active' : ''}
              onClick={() => setSelection(sel => sel?.kind === 'root' && sel.mode === 'rotate' ? null : { kind: 'root', mode: 'rotate' })}>
              <RotateCw size={12} aria-hidden="true" /> 整体朝向
            </button>
          </div>
          <div className="pose3d-bone-chips">
            {EDITABLE_BONES.filter(b => b.group === boneGroup).map(b => {
              const active = selection?.kind === 'bone' && selection.name === b.name
              const edited = Boolean(state.bones[b.name]?.some(v => Math.abs(v) > 0.005))
              return (
                <button key={b.name} type="button"
                  className={`pose3d-chip${active ? ' active' : ''}${edited ? ' edited' : ''}`}
                  onClick={() => setSelection(active ? null : { kind: 'bone', name: b.name })}>
                  {b.label}
                </button>
              )
            })}
            {selection && <button type="button" className="text-action" onClick={() => setSelection(null)}>取消选中</button>}
          </div>

          {selectedBoneDef && (
            <div className="pose3d-sliders">
              <div className="pose3d-sliders-head">
                <strong>{selectedBoneDef.label}旋转</strong>
                <button type="button" className="text-action" onClick={resetSelectedBone}>重置此关节</button>
              </div>
              <div className="pose3d-axis-grid">
                {(['X 俯仰', 'Y 扭转', 'Z 侧摆'] as const).map((label, idx) => {
                  const axis = idx as 0 | 1 | 2
                  const deg = radToDeg(selectedBoneRot[axis])
                  return (
                    <label key={label} className="pose3d-slider-row">
                      <span>{label}</span>
                      <input type="range" min={-180} max={180} step={1} value={deg}
                        onChange={e => setSelectedBoneAxis(axis, Number(e.target.value))} />
                      <small>{deg}°</small>
                    </label>
                  )
                })}
              </div>
            </div>
          )}

          {selection?.kind === 'root' && (
            <div className="pose3d-sliders">
              <div className="pose3d-sliders-head">
                <strong>整体{selection.mode === 'translate' ? '位移（米）' : '朝向（度）'}</strong>
                <button type="button" className="text-action" onClick={() => scene.updatePose3DState(s => {
                  if (selection.mode === 'translate') s.root_position = [0, 0, 0]
                  else s.root_rotation = [0, 0, 0]
                  s.preset_key = null
                })}>归零</button>
              </div>
              <div className="pose3d-axis-grid">
                {selection.mode === 'translate' ? (['X 左右', 'Y 上下', 'Z 前后'] as const).map((label, idx) => {
                  const axis = idx as 0 | 1 | 2
                  const val = state.root_position[axis]
                  return (
                    <label key={label} className="pose3d-slider-row">
                      <span>{label}</span>
                      <input type="range" min={-1.5} max={1.5} step={0.02} value={val}
                        onChange={e => scene.updatePose3DState(s => {
                          const p: Vec3 = [...s.root_position]
                          p[axis] = Number(e.target.value)
                          s.root_position = p
                        }, `pose3d-root-pos-${axis}`)} />
                      <small>{val.toFixed(2)}</small>
                    </label>
                  )
                }) : (['X 倾仰', 'Y 转身', 'Z 侧倾'] as const).map((label, idx) => {
                  const axis = idx as 0 | 1 | 2
                  const deg = radToDeg(state.root_rotation[axis])
                  return (
                    <label key={label} className="pose3d-slider-row">
                      <span>{label}</span>
                      <input type="range" min={-180} max={180} step={1} value={deg}
                        onChange={e => scene.updatePose3DState(s => {
                          const r: Vec3 = [...s.root_rotation]
                          r[axis] = degToRad(Number(e.target.value))
                          s.root_rotation = r
                        }, `pose3d-root-rot-${axis}`)} />
                      <small>{deg}°</small>
                    </label>
                  )
                })}
              </div>
            </div>
          )}
        </div>
      )}

      <div className="pose3d-footer">
        <span className="subtle">左键旋转视角 · 滚轮缩放 · 右键平移 · 点黄球或下方部位旋转关节</span>
        <div className="pose3d-actions">
          <input ref={jsonInputRef} type="file" accept="application/json,.json" hidden onChange={e => { void onImportJson(e) }} />
          <input ref={pngInputRef} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={e => { void onUploadExternalPng(e) }} />
          <button type="button" className="text-action" disabled={isUpload} onClick={() => jsonInputRef.current?.click()}>
            <Upload size={13} aria-hidden="true" /> 导入 Pose JSON
          </button>
          <button type="button" className="text-action" disabled={isUpload} onClick={onExportJson}>
            <Download size={13} aria-hidden="true" /> 导出 JSON
          </button>
          <button type="button" className="text-action" onClick={() => pngInputRef.current?.click()}>
            <ImageUp size={13} aria-hidden="true" /> 上传外部 3D 图
          </button>
        </div>
      </div>
    </div>
  )
})

function syncStateToEngine(engine: EngineState, state: ScenePose3DState, showOutline: boolean, syncCamera: boolean): void {
  const { vrm, bodyRoot, solidMat, sculpt, outlines, camera, orbit } = engine
  if (!vrm || !bodyRoot || !solidMat) return

  // 1. Body color, sculpting, scale, and head ratio
  solidMat.color.set(state.body.color)
  const outCol = bodyOutlineColor(new THREE.Color(state.body.color))
  for (const entry of outlines) {
    entry.mesh.visible = showOutline
    entry.material.uniforms.outlineColor.value.copy(outCol)
    entry.material.uniforms.thickness.value = showOutline ? 4.0 : 0.0
  }
  if (sculpt) {
    applyBodySculpt(sculpt, state.body)
  }
  const rawHead = vrm.humanoid.getRawBoneNode('head')
  if (rawHead) rawHead.scale.setScalar(state.body.head_scale)

  // 2. Reset all normalized bones then apply stored Euler rotations
  for (const name of Object.keys(vrm.humanoid.normalizedHumanBones)) {
    const node = vrm.humanoid.getNormalizedBoneNode(name as VRMHumanBoneName)
    if (node) node.rotation.set(0, 0, 0)
  }
  for (const [name, [rx, ry, rz]] of Object.entries(state.bones)) {
    const node = vrm.humanoid.getNormalizedBoneNode(name as VRMHumanBoneName)
    if (node) node.rotation.set(rx, ry, rz)
  }
  vrm.update(0)

  // 3. Root transform (scale + floor-aligned offset + user offset + rotation)
  bodyRoot.scale.setScalar(state.body.scale)
  const yOff = engine.baseFeetOffset * state.body.scale
  bodyRoot.position.set(state.root_position[0], yOff + state.root_position[1], state.root_position[2])
  bodyRoot.rotation.set(state.root_rotation[0], state.root_rotation[1], state.root_rotation[2])
  bodyRoot.updateMatrixWorld(true)

  // 4. Camera (skip while user is actively orbiting)
  if (syncCamera) {
    camera.position.set(state.camera.position[0], state.camera.position[1], state.camera.position[2])
    orbit.target.set(state.camera.target[0], state.camera.target[1], state.camera.target[2])
    if (Math.abs(camera.fov - state.camera.fov) > 0.01) {
      camera.fov = state.camera.fov
      camera.updateProjectionMatrix()
    }
    orbit.update()
  }
}

export default Pose3DEditor
