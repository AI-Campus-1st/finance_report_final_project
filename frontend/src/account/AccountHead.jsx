// 닉네임과 가입일 (한국 시간 기준). 사진 대신 닉네임 첫 글자 표시
export default function AccountHead({ user }) {
  return (
    <div className="account-head">
      <span className="avatar" aria-hidden="true">
        {user.nickname[0]}
      </span>
      <div>
        <p>
          <strong>{user.nickname}</strong> 님
        </p>
        {user.joinedOn && <p className="small muted">가입일 {user.joinedOn}</p>}
      </div>
    </div>
  )
}
