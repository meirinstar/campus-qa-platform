'use client'

import { useEffect, useState } from 'react'
import { studentApi } from '@/lib/api'
import type { CourseItem, CreditSummary, StudentProfile } from '@/lib/types'
import { BookOpen, GraduationCap, RefreshCw, UserCheck } from 'lucide-react'

const EMPTY_FORM = { student_no: '', major: '', grade_year: '' }

export default function AcademicsPage() {
  const [profile, setProfile] = useState<StudentProfile | null>(null)
  const [summary, setSummary] = useState<CreditSummary | null>(null)
  const [courses, setCourses] = useState<CourseItem[]>([])
  const [form, setForm] = useState(EMPTY_FORM)
  const [editing, setEditing] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  const load = async () => {
    setLoading(true)
    try {
      const p = await studentApi.getProfile()
      setProfile(p)
      if (p.bound) {
        const [s, c] = await Promise.all([studentApi.getCredits(), studentApi.listCourses()])
        setSummary(s)
        setCourses(c)
      }
    } catch (err: any) {
      setError(err.message || '加载失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setMessage('')
    setSaving(true)
    try {
      await studentApi.bindProfile(form.student_no.trim(), form.major.trim(), form.grade_year.trim())
      setMessage('学籍信息已保存')
      setEditing(false)
      await load()
    } catch (err: any) {
      setError(err.message || '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const startEdit = () => {
    if (profile?.bound) {
      setForm({
        student_no: profile.student_no,
        major: profile.major,
        grade_year: profile.grade_year,
      })
    }
    setEditing(true)
  }

  if (loading) {
    return (
      <div className="max-w-5xl mx-auto p-8">
        <div className="flex items-center gap-2 text-gray-500">
          <RefreshCw size={18} className="animate-spin" /> 加载学业数据…
        </div>
      </div>
    )
  }

  const showForm = !profile?.bound || editing

  return (
    <div className="max-w-5xl mx-auto p-8">
      <div className="flex items-start justify-between mb-6">
        <div>
          <h2 className="text-2xl font-bold text-gray-800">我的学业</h2>
          <p className="text-sm text-gray-500 mt-1">
            绑定学号后，可以直接问「我还差多少学分」「我高数考了多少分」
          </p>
        </div>
        {profile?.bound && !editing && (
          <button
            onClick={startEdit}
            className="px-4 py-2 text-sm border border-gray-300 rounded-lg text-gray-600 hover:bg-gray-50"
          >
            修改学籍信息
          </button>
        )}
      </div>

      {message && <div className="mb-4 p-3 bg-green-50 text-green-700 rounded-lg text-sm">{message}</div>}
      {error && <div className="mb-4 p-3 bg-red-50 text-red-600 rounded-lg text-sm">{error}</div>}

      {showForm && (
        <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-6 mb-6">
          <h3 className="flex items-center gap-2 text-lg font-medium text-gray-800 mb-4">
            <UserCheck size={20} /> {profile?.bound ? '修改学籍信息' : '绑定学号'}
          </h3>
          <form onSubmit={handleSubmit} className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">学号</label>
              <input
                value={form.student_no}
                onChange={(e) => setForm({ ...form, student_no: e.target.value })}
                placeholder="2024010101"
                className="w-full px-4 py-2.5 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500"
                required
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">专业</label>
              <input
                value={form.major}
                onChange={(e) => setForm({ ...form, major: e.target.value })}
                placeholder="计算机科学与技术"
                className="w-full px-4 py-2.5 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500"
                required
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">入学年级</label>
              <input
                value={form.grade_year}
                onChange={(e) => setForm({ ...form, grade_year: e.target.value })}
                placeholder="2024"
                className="w-full px-4 py-2.5 border border-gray-300 rounded-lg outline-none focus:ring-2 focus:ring-blue-500"
                required
              />
            </div>
            <div className="md:col-span-3 flex items-center gap-3">
              <button
                type="submit"
                disabled={saving}
                className="px-6 py-2.5 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:bg-blue-300 transition"
              >
                {saving ? '保存中…' : '保存'}
              </button>
              {profile?.bound && (
                <button
                  type="button"
                  onClick={() => setEditing(false)}
                  className="px-4 py-2.5 text-gray-600 hover:text-gray-800"
                >
                  取消
                </button>
              )}
              <p className="text-xs text-gray-400 md:ml-auto">
                演示环境由学生自助绑定；生产环境应接入学校统一身份认证校验学号归属
              </p>
            </div>
          </form>
        </div>
      )}

      {profile?.bound && summary?.bound && (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-6">
            <StatCard label="已修学分" value={`${summary.earned_credits}`} hint={`共 ${summary.course_count} 门课程`} />
            <StatCard
              label="培养方案要求"
              value={summary.required_total ? `${summary.required_total}` : '未维护'}
              hint={summary.required_total ? `${summary.grade_year} 级 ${summary.major}` : '请联系教务处'}
            />
            <StatCard
              label="还差学分"
              value={summary.gap_credits === null ? '—' : `${summary.gap_credits}`}
              hint={summary.gap_credits !== null && summary.gap_credits <= 0 ? '已满足毕业学分要求' : '按已通过课程计算'}
              accent={summary.gap_credits !== null && summary.gap_credits <= 0 ? 'green' : 'blue'}
            />
            <StatCard
              label="加权平均绩点"
              value={summary.gpa.toFixed(2)}
              hint={summary.gpa >= 2.0 ? '达到学位授予 2.0 要求' : '低于 2.0，需规划重修'}
              accent={summary.gpa >= 2.0 ? 'green' : 'red'}
            />
          </div>

          {Object.keys(summary.required_by_module).length > 0 && (
            <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-6 mb-6">
              <h3 className="text-lg font-medium text-gray-800 mb-4">模块学分进度</h3>
              <div className="space-y-4">
                {Object.entries(summary.required_by_module).map(([module, need]) => {
                  const have = summary.by_module[module] || 0
                  const percent = need > 0 ? Math.min(100, Math.round((have / need) * 100)) : 0
                  return (
                    <div key={module}>
                      <div className="flex justify-between text-sm text-gray-600 mb-1">
                        <span>{module}</span>
                        <span>{have} / {need} 学分</span>
                      </div>
                      <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
                        <div className="h-full bg-blue-500 rounded-full" style={{ width: `${percent}%` }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {summary.failed_courses.length > 0 && (
            <div className="mb-6 p-4 bg-red-50 border border-red-100 rounded-xl text-sm text-red-700">
              未通过课程 {summary.failed_courses.length} 门：
              {summary.failed_courses
                .map((c) => `《${c.course_name}》${c.score} 分`)
                .join('、')}
              。可以问我「重修怎么报名」，也可以查看学籍管理规定第六条。
            </div>
          )}

          <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
            <div className="flex items-center gap-2 px-6 py-4 border-b border-gray-100">
              <BookOpen size={18} className="text-gray-500" />
              <h3 className="text-lg font-medium text-gray-800">成绩单</h3>
              <span className="text-sm text-gray-400 ml-auto">{courses.length} 条记录</span>
            </div>
            {courses.length === 0 ? (
              <p className="p-6 text-sm text-gray-500">
                还没有成绩记录。教务导入成绩后，这里会显示每一门课的成绩与绩点。
              </p>
            ) : (
              <table className="w-full text-sm">
                <thead className="bg-gray-50 text-gray-500">
                  <tr>
                    <th className="text-left font-medium px-6 py-3">课程</th>
                    <th className="text-left font-medium px-4 py-3">学期</th>
                    <th className="text-right font-medium px-4 py-3">学分</th>
                    <th className="text-right font-medium px-4 py-3">成绩</th>
                    <th className="text-right font-medium px-4 py-3">绩点</th>
                    <th className="text-left font-medium px-6 py-3">模块</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100">
                  {courses.map((c) => (
                    <tr key={c.id} className="hover:bg-gray-50">
                      <td className="px-6 py-3 text-gray-800">
                        {c.course_name}
                        {c.is_retake && <span className="ml-2 text-xs text-amber-600">重修</span>}
                      </td>
                      <td className="px-4 py-3 text-gray-500">{c.semester || '—'}</td>
                      <td className="px-4 py-3 text-right text-gray-600">{c.credits}</td>
                      <td className={`px-4 py-3 text-right font-medium ${c.score >= 60 ? 'text-gray-800' : 'text-red-600'}`}>
                        {c.score}
                      </td>
                      <td className="px-4 py-3 text-right text-gray-600">{c.grade_point.toFixed(1)}</td>
                      <td className="px-6 py-3 text-gray-500">{c.module}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </>
      )}

      {profile?.bound && !summary?.bound && (
        <div className="bg-white rounded-xl border border-gray-200 p-6 text-sm text-gray-500">
          已绑定学号，但还没有成绩数据。
        </div>
      )}
    </div>
  )
}

function StatCard({
  label,
  value,
  hint,
  accent = 'blue',
}: {
  label: string
  value: string
  hint: string
  accent?: 'blue' | 'green' | 'red'
}) {
  const color =
    accent === 'green' ? 'text-green-600' : accent === 'red' ? 'text-red-600' : 'text-gray-900'
  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-5">
      <p className="text-sm text-gray-500">{label}</p>
      <p className={`mt-2 text-3xl font-semibold ${color}`}>{value}</p>
      <p className="mt-1 text-xs text-gray-400">{hint}</p>
    </div>
  )
}
