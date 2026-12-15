import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  ANIMA_3DPOSE_0PX,
  ANIMA_3DPOSE_OUTLINE,
  defaultPose3D,
  defaultPose3DState,
  mirrorPose3DState,
  normalizePose3D,
  parseImportedPoseJson,
  pose3DRenderSignature,
  quatToEulerXYZ,
  swapBoneSide,
} from './pose3d.ts'

describe('pose3d helpers', () => {
  it('swaps left/right bone names and mirrors rotations cleanly', () => {
    assert.equal(swapBoneSide('leftUpperArm'), 'rightUpperArm')
    assert.equal(swapBoneSide('rightLowerLeg'), 'leftLowerLeg')
    assert.equal(swapBoneSide('spine'), 'spine')

    const base = defaultPose3DState()
    base.root_position = [0.2, 0.1, -0.3]
    base.root_rotation = [0.1, 0.4, -0.2]
    base.bones = {
      spine: [0.1, 0.2, -0.3],
      leftUpperArm: [0.05, 0.15, 0.85],
    }
    const mirrored = mirrorPose3DState(base)
    assert.deepEqual(mirrored.root_position, [-0.2, 0.1, -0.3])
    assert.deepEqual(mirrored.root_rotation, [0.1, -0.4, 0.2])
    assert.deepEqual(mirrored.bones.spine, [0.1, -0.2, 0.3])
    assert.deepEqual(mirrored.bones.rightUpperArm, [0.05, -0.15, -0.85])
    assert.equal(mirrored.bones.leftUpperArm, undefined)
  })

  it('normalizes untrusted pose3d drafts safely', () => {
    const out = normalizePose3D({
      enabled: true,
      model: ANIMA_3DPOSE_0PX,
      strength: 5,
      start: 0.7,
      end: 0.2,
      render_id: 'not-a-uuid',
      state: {
        body: { preset: 'tall', scale: 9, color: 'bad' },
        bones: { head: [1, 2, 3], invalidBone: [0, 0, 0] },
      },
    })
    assert.ok(out)
    assert.equal(out.enabled, true)
    assert.equal(out.model, ANIMA_3DPOSE_0PX)
    assert.equal(out.strength, 2)
    assert.equal(out.start, 0.7)
    assert.equal(out.end, 0.7)
    assert.equal(out.render_id, null)
    assert.equal(out.state?.body.scale, 1.25)
    assert.equal(out.state?.body.color, '#5fa2d6')
    assert.deepEqual(out.state?.bones.head, [1, 2, 3])
    assert.equal(out.state?.bones.invalidBone, undefined)
  })

  it('parses both native pose JSON and standard VRMPose quaternion JSON', () => {
    const fb = defaultPose3DState()
    const native = parseImportedPoseJson(JSON.stringify(fb), fb)
    assert.deepEqual(native.bones.leftUpperArm, fb.bones.leftUpperArm)

    // 90° around Z: q = [0, 0, sin(45°), cos(45°)]
    const s = Math.SQRT1_2
    const [ex, ey, ez] = quatToEulerXYZ(0, 0, s, s)
    assert.ok(Math.abs(ex) < 1e-4 && Math.abs(ey) < 1e-4 && Math.abs(ez - Math.PI / 2) < 1e-4)

    const vrmPose = parseImportedPoseJson(JSON.stringify({
      leftUpperArm: { rotation: [0, 0, s, s] },
      unknownBone: { rotation: [0, 0, 0, 1] },
    }), fb)
    assert.ok(Math.abs(vrmPose.bones.leftUpperArm[2] - Math.PI / 2) < 1e-4)
    assert.equal(vrmPose.bones.unknownBone, undefined)
  })

  it('changes render signature when canvas size or outline model changes', () => {
    const p = defaultPose3D(true)
    const sigA = pose3DRenderSignature(p, 832, 1216)
    const sigB = pose3DRenderSignature({ ...p, model: ANIMA_3DPOSE_0PX }, 832, 1216)
    const sigC = pose3DRenderSignature({ ...p, model: ANIMA_3DPOSE_OUTLINE }, 1024, 1024)
    assert.notEqual(sigA, sigB)
    assert.notEqual(sigA, sigC)
  })
})
